"""重建知识库向量索引（清理后重灌）。

为什么需要它：`VectorStoreService.load_document()` 只做 MD5 去重后**追加**。
只要 TXT 内容变动，MD5 就变，整个文件会被重新解析入库，而**旧分片不会被删除**——
结果是同一个景点在库里存在新旧两份，检索时互相干扰、去重逻辑也会算错。

正确顺序：按 metadata.source 删掉该文件的旧分片 → 再让 load_document() 重新灌。

用法（在项目根目录）：
    python scripts/reindex_kb.py              # 全部文件重建
    python scripts/reindex_kb.py --only 川西   # 只重建文件名含「川西」的
    python scripts/reindex_kb.py --stats      # 只看当前库里有多少条，不做修改
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from agents.rag.vector_store import VectorStoreService  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "agents", "data")
MD5_FILE = os.path.join(ROOT, "agents", "md5.text")


def stats(col) -> tuple[int, int]:
    metas = col.get(include=["metadatas"]).get("metadatas") or []
    return len(metas), len({m.get("attraction") for m in metas})


def delete_by_filename(col, targets: list[str]) -> tuple[int, list[str]]:
    """按**文件名**删除分片，返回 (删除条数, 库里出现过的 source 形态样例)。

    为什么不能直接 `delete(where={"source": 绝对路径})`：
    若向量库是随部署包从本机上传的，metadata.source 存的是 Windows 路径
    （`C:\\Users\\...\\agents\\data\\川西旅游景点.txt`），拿 Linux 的
    `/opt/journey-api/agents/data/川西旅游景点.txt` 去精确匹配会**一条都删不掉**，
    而且不报错 —— 表现为"重建后 301 条"，同一景点新旧两份。
    故统一只比文件名。
    """
    wanted = {os.path.basename(p) for p in targets}
    data = col.get(include=["metadatas"])
    ids = data.get("ids") or []
    metas = data.get("metadatas") or []

    stale_ids: list[str] = []
    sources: set[str] = set()
    for cid, meta in zip(ids, metas):
        src = str((meta or {}).get("source", ""))
        if not src:
            continue
        sources.add(src)
        # 两种平台的分隔符都要能切出文件名
        if os.path.basename(src.replace("\\", "/")) in wanted:
            stale_ids.append(cid)

    if stale_ids:
        col.delete(ids=stale_ids)
    return len(stale_ids), sorted(sources)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="只重建文件名包含该关键字的数据文件")
    parser.add_argument("--stats", action="store_true", help="仅统计，不修改")
    parser.add_argument(
        "--if-changed",
        action="store_true",
        help="仅当数据文件指纹与 md5.text 不一致时才重建（纯代码部署可跳过，省一次全量 embedding）",
    )
    args = parser.parse_args()

    vs = VectorStoreService()
    col = vs.vector_store._collection

    total, uniq = stats(col)
    print(f"当前库：{total} 条分片 / {uniq} 个不重复景点")
    if args.stats:
        return 0

    if args.if_changed and not args.only:
        current = {
            hashlib.md5(open(p, "rb").read()).hexdigest()
            for p in glob.glob(os.path.join(DATA_DIR, "*.txt"))
        }
        recorded = set()
        if os.path.exists(MD5_FILE):
            recorded = {ln.strip() for ln in open(MD5_FILE, encoding="utf-8") if ln.strip()}
        if current and current <= recorded:
            print("数据文件无变动，跳过重建（代码部署不需要重灌向量库）")
            return 0
        print("检测到数据文件变动，开始重建")

    files = sorted(glob.glob(os.path.join(DATA_DIR, "*.txt")))
    if args.only:
        files = [f for f in files if args.only in os.path.basename(f)]
        if not files:
            print(f"没找到文件名包含「{args.only}」的数据文件")
            return 1

    removed, sources = delete_by_filename(col, files)
    print(f"已删除 {removed} 条旧分片（覆盖 {len(files)} 个数据文件）")
    if sources:
        print(f"库中 source 形态示例：{sources[0]}")

    # 关键保险：先清空 md5 指纹再重灌。
    # 否则若文件内容恰好与历史某次一致（例如回滚部署），load_document() 会认为"已入库"直接跳过，
    # 而分片刚被删掉 —— 索引就被清空却没人补回来。
    if os.path.exists(MD5_FILE):
        open(MD5_FILE, "w", encoding="utf-8").close()

    vs.load_document()

    total, uniq = stats(col)
    print(f"重建后：{total} 条分片 / {uniq} 个不重复景点")
    if total != uniq:
        print("⚠ 分片数 != 景点数：可能存在超长景点被切成多片（正常）或仍有残留重复（需排查）")

    # md5.text 收敛为当前文件的指纹，避免历史行无限堆积
    fingerprints = []
    for path in sorted(glob.glob(os.path.join(DATA_DIR, "*.txt"))):
        with open(path, "rb") as f:
            fingerprints.append(hashlib.md5(f.read()).hexdigest())
    if os.path.exists(MD5_FILE):
        with open(MD5_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(fingerprints) + "\n")
        print(f"md5.text 已整理为 {len(fingerprints)} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
