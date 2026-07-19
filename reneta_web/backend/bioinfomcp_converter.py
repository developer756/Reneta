import ast
import os
import re
import subprocess
from pathlib import Path

import pymupdf
from dotenv import load_dotenv
from llm_providers import DEFAULT_LLM_PROVIDER, normalize_llm_provider

load_dotenv()


'''
# 0. Check whether that particular library is already installed (otherwise cannot run the help function)
# 1. Run the --help function
# 2. Let GPT-4 analyze the result from the help manual, attain the
    a) What tools are there
        i) For each tools, what is the input, output
        ii) the CLI command, error handling
        iii) capture output
        iv) check output whether it is correct
'''


class BioinfoMCP():
    def __init__(self, model=DEFAULT_LLM_PROVIDER):
        prompt_path = Path(__file__).resolve().parent / "system_prompt.txt"
        self.sys_prompt = prompt_path.read_text(encoding="utf-8")
        self.provider = normalize_llm_provider(model)
        self.api_model_name = None

        if self.provider == "openai":
            from openai import OpenAI
            openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
            if not openai_api_key:
                raise RuntimeError("Missing OPENAI_API_KEY for ChatGPT backend.")
            self.api_model_name = (os.getenv("OPENAI_MODEL_NAME", "gpt-5.5") or "gpt-5.5").strip()
            self.client = OpenAI(
                api_key=openai_api_key
            )

        elif self.provider == "deepseek":
            from openai import OpenAI
            deepseek_api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
            if not deepseek_api_key:
                raise RuntimeError("Missing DEEPSEEK_API_KEY for DeepSeek backend.")
            self.api_model_name = (os.getenv("DEEPSEEK_MODEL_NAME", "deepseek-chat") or "deepseek-chat").strip()
            self.client = OpenAI(
                api_key=deepseek_api_key,
                base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").strip(),
            )
        else:
            raise ValueError(f"Unsupported model provider: {self.provider}")
        print(f"Succesfully created backend={self.provider}, model={self.api_model_name}")
        
        
    
    def is_tool_available(self, tool_name):
        """Check whether that tool is installed or not"""
        try:
            vers_result = subprocess.run([tool_name, '--version'],
                                         capture_output=True, timeout=20, text=True)
            print(f"{tool_name} is installed")
            return True
        except:
            print(f"{tool_name} is not installed!")
            return False
    
    def extract_help_document(self, tool_name, manual, run_help_command=False):
        """Extract help text from tool"""
        if not run_help_command: # document provided by user, no need to run the help command
            manual_path = Path(str(manual)).expanduser().resolve()
            if not manual_path.exists():
                raise FileNotFoundError(f"Manual file not found: {manual_path}")

            ext = manual_path.suffix.lower()
            if ext == ".pdf":
                pdf_doc = pymupdf.open(str(manual_path))
                manual_content = ""
                for page in pdf_doc:
                    text = page.get_text()
                    manual_content += text
                return manual_content

            if ext in {".md", ".markdown", ".txt"}:
                return manual_path.read_text(encoding="utf-8", errors="ignore")

            raise ValueError(
                f"Unsupported manual file type: {ext}. "
                "Supported file types are .pdf, .md, .markdown, .txt"
            )
            
        if self.is_tool_available(tool_name):
            try:
                result = subprocess.run([tool_name, manual],
                                         capture_output=True, timeout=30, text=True)
                return result.stdout + result.stderr
            except:
                return None

    def generate_prompt(self, tool_name, help_docs):
        """Generate the Prompt that later will be send to the OpenAI client"""
        prompt = f"""
        Convert the following bioinformatics tool into an MCP tool definition.

        Tool Name: {tool_name}
        Help Document:
        {help_docs}

        Parse the Input parameters correctly, follow the MCP best practices, and provide the complete python code with the @mcp.tool() decorator.
        You MUST wrap final code in a fenced code block starting with ```python and ending with ```.
        Do not output analysis text outside the code block.
        """
        return prompt

    def _chat_completion(self, prompt: str) -> str:
        if self.provider in {"openai", "deepseek"}:
            response = self.client.chat.completions.create(
                messages=[
                    {
                        "role": "system",
                        "content": self.sys_prompt,
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
                model=self.api_model_name,
                temperature=0.1
            )
            return response.choices[0].message.content

        raise ValueError(f"Unsupported model provider: {self.provider}")
    
    def parse_mcpcode(self, gpt_response):
        # 1) strict python fence
        candidates = re.findall(r"```python\s*(.*?)\s*```", gpt_response, re.DOTALL | re.IGNORECASE)
        # 2) py fence
        if not candidates:
            candidates = re.findall(r"```py\s*(.*?)\s*```", gpt_response, re.DOTALL | re.IGNORECASE)
        # 3) generic fence
        if not candidates:
            candidates = re.findall(r"```\s*(.*?)\s*```", gpt_response, re.DOTALL)
        # 4) fallback: raw content
        if not candidates and "@mcp.tool" in gpt_response:
            candidates = [gpt_response.strip()]
        if not candidates:
            snippet = (gpt_response or "")[:300].replace("\n", "\\n")
            return (0, f"There is no python code found in the gpt_response. head={snippet}", None)

        last_error = None
        for code in candidates:
            try:
                ast.parse(code)
            except SyntaxError as e:
                last_error = f"Code is not working with the following SyntaxError: {e}"
                continue

            if '@mcp.tool' not in code:
                last_error = "Code is missing the @mcp.tool() decorator"
                continue

            return (1, None, code)

        return (0, last_error or "No valid MCP python code candidate found", candidates[0] if candidates else None)
    
    def refine_after_feedback(self, tool_name, code, error_message):
        prompt = f"""
            The initial code block for {tool_name}:
            ```python
            {code}
            ```
            contains the following Error:
            {error_message}

            Please fix the code and ensure that 
            1. Cover every internal functions of the tool
            2. Has proper error handling
            3. Validates input parameters
            4. Returns structured output
            5. Follows MCP best practices

            Provide only the corrected python code.

        """
        response_content = self._chat_completion(prompt)
        # output_file = open(f'./mcp_result/raw_{tool_name}', 'w')
        # output_file.write(response_content)
        return self.parse_mcpcode(response_content)

    def autogenerate_mcp_tool(self, tool_name, manual, run_help_command):
        """Autogenerate the MCP Tool using the extracted help documents"""
        help_docs = self.extract_help_document(tool_name, manual, run_help_command)
        # web_docs = self.fetch_web_docs(tool_name)
        prompt = self.generate_prompt(tool_name, help_docs)
        # Call the OpenAI Client to do Chat Completion
        response_content = self._chat_completion(prompt)
        #print(response_content)
        # output_file = open(f'./mcp_result/raw_{tool_name}', 'w')
        # output_file.write(response.choices[0].message.content)
        print(response_content)
        return self.parse_mcpcode(response_content)
