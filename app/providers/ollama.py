import json, copy
from typing import Dict, Any, List, Optional
from ollama import AsyncClient
from app.providers.base import BaseLLMProvider
from app.models import Message, AgentResult, AgentToolCall

class OllamaAdapter(BaseLLMProvider):
    def __init__(self, model_name: str, host: str = "http://localhost:11434", headers: dict = None):
        super().__init__(model_name)
        self.client = AsyncClient(host=host, headers=headers or {})

    def _sanitize_tools_for_ollama(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Strips advanced JSON schema features (anyOf, additionalProperties) that crash Ollama."""
        clean_tools = copy.deepcopy(tools)
        def _clean_node(node):
            if not isinstance(node, dict):            # 1. Resolve anyOf unions (defaulting to the first valid type)
                return
            if "anyOf" in node and isinstance(node["anyOf"], list):
                node["type"] = node["anyOf"][0].get("type", "string")
                del node["anyOf"]
            for key in ["additionalProperties", "default", "title"]:
                if key in node:
                    del node[key]
            for k, v in node.items():
                if isinstance(v, dict):
                    _clean_node(v)
                elif isinstance(v, list):
                    for item in v:
                        _clean_node(item)

        for tool in clean_tools:
            _clean_node(tool.get("function", {}).get("parameters", {}))

        return clean_tools

    def _format_messages(self, messages: List[Message]) -> List[Dict[str, Any]]:
        formatted = []
        for msg in messages:
            if msg.role == "tool":
                formatted.append({
                    "role": "tool",
                    "content": json.dumps(msg.tool_result)
                })
            elif msg.role == "assistant" and msg.tool_calls:
                raw_calls = [{
                    "function": {"name": tc.name, "arguments": tc.args}
                } for tc in msg.tool_calls]
                formatted.append({"role": "assistant", "tool_calls": raw_calls, "content": msg.content})
            else:
                formatted.append({"role": msg.role, "content": msg.content})
        return formatted
    
    async def generate_structured_json(self, messages: List[Message], schema: Dict[str, Any]) -> Any:
        try:
            formatted_messages = self._format_messages(messages)
            response = await self.client.chat(
                model=self.model_name,
                messages=formatted_messages,
                think=False,
                format=schema,
                options={"temperature": 0.0} # Low temperature for reliable planning
            )
            content = response.get("message", {}).get("content", "{}")
            return json.loads(content)

        except Exception as e:
            return {
                "message": f"An error happened while generating structured JSON from Ollama model {self.model_name}",
                "error": str(e),
                "status_code": 500
            }

    async def invoke_tool_agent(self, messages: List[Message], tools: List[Dict[str, Any]]) -> AgentResult | dict:
        try:
            print("DEBUG-TOOL:\n \n", tools, "\n \n")
            safe_tools = self._sanitize_tools_for_ollama(tools) if tools else None
            print("DEBUG-MESSAGE:\n \n",self._format_messages(messages), "\n \n")
            response = await self.client.chat(
                model=self.model_name,
                messages=self._format_messages(messages),
                tools=safe_tools, 
                think=False
            )
            print("RESPONSE\n \n", response, "\n \n")
            if hasattr(response, 'message'):
                msg_obj = response.message
                text_content = getattr(msg_obj, 'content', "")
                raw_tool_calls = getattr(msg_obj, 'tool_calls', []) or []
                input_tokens = getattr(response, 'prompt_eval_count', 0) or 0
                output_tokens = getattr(response, 'eval_count', 0) or 0
            else:
                msg_obj = response.get("message", {})
                text_content = msg_obj.get("content", "")
                raw_tool_calls = msg_obj.get("tool_calls", []) or []
                input_tokens = response.get("prompt_eval_count", 0) or 0
                output_tokens = response.get("eval_count", 0) or 0
            normalized_calls = []
            if raw_tool_calls:
                for tc in raw_tool_calls:
                    if hasattr(tc, 'function'):
                        func = tc.function
                        name = getattr(func, 'name', "")
                        args = getattr(func, 'arguments', {})
                    else:
                        func = tc.get("function", {})
                        name = func.get("name", "")
                        args = func.get("arguments", {})
                    
                    normalized_calls.append(AgentToolCall(
                        id=None,
                        name=name,
                        args=args
                    ))
            return AgentResult(
                text=text_content,
                tool_calls=normalized_calls,
                raw_response=response,
                input_tokens=input_tokens,
                output_tokens=output_tokens
            )
        except Exception as e:
            return {
                "message": f"An error happened while invoking the tool agent in Ollama model {self.model_name}",
                "error": str(e),
                "status_code": 500
            }

    async def stream_text(self, messages: List[Message]):
        try:
            formatted_messages = self._format_messages(messages)
            stream = await self.client.chat(
                think=False,
                model=self.model_name,
                messages=formatted_messages,
                stream=True
            )
            async for chunk in stream:
                content = chunk.get("message", {}).get("content", "")
                if content:
                    yield content
        except Exception as e:
            yield {
                "message": f"An error happened while streaming text from Ollama model {self.model_name}",
                "error": str(e),
                "status_code": 500
            }