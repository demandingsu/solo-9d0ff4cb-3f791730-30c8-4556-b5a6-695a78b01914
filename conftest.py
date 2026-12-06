"""pytest 配置：把项目根加入 sys.path，便于直接运行 pytest。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
