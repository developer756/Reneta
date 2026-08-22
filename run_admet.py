"""
Reneta ADMET 药物性质预测脚本
==============================
功能：
  - 支持单个 SMILES 字符串输入
  - 支持从 CSV/TXT 文件批量读取化合物
  - 调用 Reneta A1 Agent 执行 ADMET 分析
  - 结果保存为 JSON + 可读文本报告

环境准备：
  1. 按照 Reneta 官方文档跑 setup.sh 配置好环境
  2. pip install anthropic
  3. 设置环境变量：export ANTHROPIC_API_KEY="sk-ant-..."

运行示例：
  # 单个化合物
  python run_admet.py --smiles "CC(C)CC1=CC=C(C=C1)C(C)C(=O)O"

  # 批量（CSV 文件需含 smiles 列）
  python run_admet.py --input compounds.csv

  # 指定输出目录
  python run_admet.py --smiles "CCO" --output ./results
"""

import os
import json
import argparse
import datetime
from pathlib import Path


# ── 依赖检查 ──────────────────────────────────────────────────────────────────

def check_dependencies():
    """运行前检查必要依赖和环境变量"""
    errors = []

    # 检查 Reneta 是否安装
    try:
        from reneta_runtime.agent import A1  # noqa: F401
    except ImportError:
        errors.append(
            "❌ reneta_runtime 未安装或环境未激活。\n"
            "   请先执行：source reneta_env/setup.sh 或 conda activate reneta_runtime"
        )

    # 检查 API Key
    if not os.environ.get("ANTHROPIC_API_KEY"):
        errors.append(
            "❌ 未设置 ANTHROPIC_API_KEY。\n"
            "   请执行：export ANTHROPIC_API_KEY='sk-ant-你的key'"
        )

    if errors:
        print("\n".join(errors))
        raise SystemExit(1)

    print("✅ 依赖检查通过")


# ── 化合物输入处理 ─────────────────────────────────────────────────────────────

def load_compounds(smiles: str = None, input_file: str = None) -> list[dict]:
    """
    返回格式：[{"name": "...", "smiles": "..."}, ...]
    """
    compounds = []

    if smiles:
        compounds.append({"name": "compound_1", "smiles": smiles.strip()})

    if input_file:
        path = Path(input_file)
        if not path.exists():
            raise FileNotFoundError(f"输入文件不存在：{input_file}")

        if path.suffix == ".csv":
            import csv
            with open(path, newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                # 自动识别 smiles/SMILES/Smiles 列名
                headers = reader.fieldnames or []
                smiles_col = next(
                    (h for h in headers if h.lower() == "smiles"), None
                )
                name_col = next(
                    (h for h in headers if h.lower() in ("name", "id", "compound")), None
                )
                if not smiles_col:
                    raise ValueError(
                        f"CSV 文件中未找到 smiles 列，当前列名：{headers}"
                    )
                for i, row in enumerate(reader):
                    compounds.append({
                        "name": row.get(name_col, f"compound_{i+1}") if name_col else f"compound_{i+1}",
                        "smiles": row[smiles_col].strip()
                    })

        elif path.suffix == ".txt":
            with open(path, encoding="utf-8") as f:
                for i, line in enumerate(f):
                    line = line.strip()
                    if line and not line.startswith("#"):
                        # 支持 "name smiles" 或纯 smiles 两种格式
                        parts = line.split()
                        if len(parts) >= 2:
                            compounds.append({"name": parts[0], "smiles": parts[1]})
                        else:
                            compounds.append({"name": f"compound_{i+1}", "smiles": parts[0]})
        else:
            raise ValueError(f"不支持的文件格式：{path.suffix}，请使用 .csv 或 .txt")

    if not compounds:
        raise ValueError("未提供任何化合物，请使用 --smiles 或 --input 参数")

    print(f"📦 共加载 {len(compounds)} 个化合物")
    return compounds


# ── Reneta Agent 初始化 ───────────────────────────────────────────────────────

def init_agent(data_path: str = "./data"):
    """
    初始化 Reneta A1 Agent。
    首次运行会自动下载 ~11GB datalake，请确保磁盘空间充足。
    """
    from reneta_runtime.agent import A1

    print("🤖 正在初始化 Reneta A1 Agent（首次运行需下载 datalake，约 11GB）...")
    agent = A1(
        path=data_path,
        llm="claude-sonnet-4-20250514",   # 使用 Claude Sonnet（性价比最优）
        # 如需用 Opus：llm="claude-opus-4-20250514"
    )
    print("✅ Agent 初始化完成")
    return agent


# ── ADMET 分析 ────────────────────────────────────────────────────────────────

ADMET_PROMPT_TEMPLATE = """
Predict comprehensive ADMET properties for the following compound:

Compound name: {name}
SMILES: {smiles}

Please analyze and report:
1. Absorption: oral bioavailability, Caco-2 permeability, solubility (LogS), lipophilicity (LogP)
2. Distribution: BBB penetration, plasma protein binding, volume of distribution
3. Metabolism: CYP enzyme inhibition (CYP1A2, CYP2C9, CYP2C19, CYP2D6, CYP3A4), metabolic stability
4. Excretion: half-life, clearance rate, renal clearance
5. Toxicity: hERG inhibition, AMES mutagenicity, hepatotoxicity, skin sensitization

For each property, provide:
- Predicted value or category (positive/negative, high/medium/low)
- Confidence level if available
- Brief clinical/pharmaceutical relevance

Conclude with an overall drug-likeness assessment (Lipinski's Rule of Five compliance, QED score if possible)
and key concerns or advantages for drug development.
"""


def run_admet_analysis(agent, compound: dict) -> dict:
    """
    对单个化合物执行 ADMET 分析，返回结构化结果。
    """
    name = compound["name"]
    smiles = compound["smiles"]

    print(f"\n🔬 分析化合物：{name}")
    print(f"   SMILES：{smiles}")
    print("   ⏳ 等待 Agent 执行（通常需要 1-3 分钟）...")

    prompt = ADMET_PROMPT_TEMPLATE.format(name=name, smiles=smiles)

    try:
        result = agent.go(prompt)
        return {
            "name": name,
            "smiles": smiles,
            "status": "success",
            "result": result,
            "timestamp": datetime.datetime.now().isoformat()
        }
    except Exception as e:
        print(f"   ⚠️  分析失败：{e}")
        return {
            "name": name,
            "smiles": smiles,
            "status": "error",
            "error": str(e),
            "timestamp": datetime.datetime.now().isoformat()
        }


# ── 结果保存 ──────────────────────────────────────────────────────────────────

def save_results(results: list[dict], output_dir: str):
    """将结果保存为 JSON 和可读文本报告"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    # 1. JSON（完整数据，便于程序化处理）
    json_path = out / f"admet_results_{timestamp}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n💾 JSON 结果已保存：{json_path}")

    # 2. 文本报告（可读版本）
    txt_path = out / f"admet_report_{timestamp}.txt"
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("=" * 70 + "\n")
        f.write("            STRATA_BIO_OS ADMET 分析报告\n")
        f.write(f"            生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("=" * 70 + "\n\n")

        for i, r in enumerate(results, 1):
            f.write(f"[{i}] 化合物：{r['name']}\n")
            f.write(f"    SMILES：{r['smiles']}\n")
            f.write(f"    状态：{r['status']}\n")
            f.write("-" * 70 + "\n")
            if r["status"] == "success":
                f.write(str(r["result"]))
            else:
                f.write(f"错误信息：{r.get('error', 'unknown')}")
            f.write("\n\n" + "=" * 70 + "\n\n")

    print(f"📄 文本报告已保存：{txt_path}")

    # 3. 打印简要统计
    success = sum(1 for r in results if r["status"] == "success")
    print(f"\n📊 分析完成：{success}/{len(results)} 个化合物成功")


# ── 主入口 ────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="使用 Reneta A1 Agent 进行 ADMET 药物性质预测"
    )
    parser.add_argument(
        "--smiles", type=str,
        help="单个化合物的 SMILES 字符串，例如：'CC(C)CC1=CC=C(C=C1)C(C)C(=O)O'"
    )
    parser.add_argument(
        "--input", type=str,
        help="批量输入文件路径（.csv 需含 smiles 列，.txt 每行一个 SMILES 或 'name smiles'）"
    )
    parser.add_argument(
        "--output", type=str, default="./admet_results",
        help="结果输出目录（默认：./admet_results）"
    )
    parser.add_argument(
        "--data-path", type=str, default="./data",
        help="Reneta datalake 本地路径（默认：./data）"
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # 1. 检查依赖
    check_dependencies()

    # 2. 加载化合物
    compounds = load_compounds(smiles=args.smiles, input_file=args.input)

    # 3. 初始化 Agent
    agent = init_agent(data_path=args.data_path)

    # 4. 逐个分析
    results = []
    for compound in compounds:
        result = run_admet_analysis(agent, compound)
        results.append(result)

    # 5. 保存结果
    save_results(results, output_dir=args.output)


if __name__ == "__main__":
    main()