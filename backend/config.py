import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("NIOMATE_DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.getenv("NIOMATE_DB_PATH", str(DATA_DIR / "niomate.db")))
STATIC_DIR = Path(os.getenv("NIOMATE_STATIC_DIR", str(BASE_DIR / "frontend" / "dist")))

# 蔚来（ES8 等车型）默认车辆规格：默认按 100 kWh 三元锂版，CLTC 635 km
# 75 kWh 版（CLTC 465 km）由车端数据自动识别，无需改这里
DEFAULT_VEHICLE_NAME = os.getenv("NIOMATE_VEHICLE_NAME", "我的蔚来")
DEFAULT_BATTERY_PACK = os.getenv("NIOMATE_BATTERY_PACK", "es8_100")
DEFAULT_BATTERY_CAPACITY_KWH = float(os.getenv("NIOMATE_BATTERY_KWH", "100"))
DEFAULT_CLTC_RANGE_KM = float(os.getenv("NIOMATE_CLTC_RANGE_KM", "635"))
DEFAULT_POLL_INTERVAL_SEC = int(os.getenv("NIOMATE_POLL_INTERVAL", "15"))
DEFAULT_ADAPTER = os.getenv("NIOMATE_ADAPTER", "nio_app")
HOST = os.getenv("NIOMATE_HOST", "0.0.0.0")
PORT = int(os.getenv("NIOMATE_PORT", "8090"))

# 版本与构建信息：由 Dockerfile ARG 或环境变量注入，供 /api/health 与前端展示
APP_VERSION = os.getenv("NIOMATE_VERSION", "0.0.0-dev")
APP_BUILD_DATE = os.getenv("NIOMATE_BUILD_DATE", "")
APP_GIT_COMMIT = os.getenv("NIOMATE_GIT_COMMIT", "")
