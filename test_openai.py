#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
检查 OpenAI API Key 是否有效
使用方法：
    python check_openai_key.py --api-key "sk-..."
    或直接运行，按提示输入 Key
"""

import argparse
import requests
import sys

def check_key(api_key: str, timeout: int = 10):
    """
    通过 GET /v1/models 检查 API Key 是否可用
    返回 (bool, str) -> (是否有效, 详细信息)
    """
    headers = {
        "Authorization": f"Bearer {api_key}"
    }
    url = "https://api.openai.com/v1/models"

    try:
        response = requests.get(url, headers=headers, timeout=timeout)
        if response.status_code == 200:
            return True, "✅ API Key 有效，可以正常使用。"
        elif response.status_code == 401:
            return False, "❌ API Key 无效或已过期（401 Unauthorized）。"
        elif response.status_code == 429:
            return False, "⚠️  API Key 有效，但已达到配额或速率限制（429 Too Many Requests）。"
        else:
            return False, f"❌ 未知错误，HTTP 状态码: {response.status_code}，响应内容: {response.text[:200]}"
    except requests.exceptions.Timeout:
        return False, "⏱️ 请求超时，请检查网络连接。"
    except requests.exceptions.ConnectionError:
        return False, "🔌 无法连接到 OpenAI API，请检查网络或代理设置。"
    except Exception as e:
        return False, f"⚠️ 其他错误: {str(e)}"

def main():
    parser = argparse.ArgumentParser(description="检查 OpenAI API Key 是否可用")
    parser.add_argument("--api-key", help="OpenAI API Key（如果不提供，则会交互式询问）")
    args = parser.parse_args()

    api_key = args.api_key
    if not api_key:
        api_key = input("请输入你的 OpenAI API Key (以 'sk-' 开头): ").strip()

    # 简单检查 Key 格式
    if not api_key.startswith("sk-"):
        print("⚠️ 警告: API Key 通常以 'sk-' 开头，请确认你输入的是正确的 Key。")
        proceed = input("是否继续检查? (y/n): ").strip().lower()
        if proceed != 'y':
            sys.exit(0)

    print("正在检查 API Key 可用性...")
    valid, message = check_key(api_key)
    print(message)

if __name__ == "__main__":
    main()