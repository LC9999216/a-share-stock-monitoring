import akshare as ak
import pandas as pd
import requests
import time
import os
import logging
from datetime import datetime
from typing import Optional, Dict, Any
import pandas_ta as ta
import schedule
import sys
import io
from dotenv import load_dotenv

from config_loader import config

# 加载 .env 文件中的环境变量
load_dotenv()

# 强制将标准输出设置为 UTF-8 编码，解决 Windows 下的终端乱码问题
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# 强制禁用 HTTP/HTTPS 代理（直连），解决挂国外代理导致无法获取国内数据的问题
for proxy_env in ['http_proxy', 'https_proxy', 'all_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY']:
    if proxy_env in os.environ:
        del os.environ[proxy_env]

# ================== 日志配置 ==================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# ================== 配置区 ==================
# 从配置文件加载监控列表
A_STOCKS = config.a_stocks
FUTURES = config.futures

# 从环境变量获取 webhook URL，避免硬编码敏感信息
FEISHU_WEBHOOK: Optional[str] = os.getenv("FEISHU_WEBHOOK")
if not FEISHU_WEBHOOK:
    logger.warning("FEISHU_WEBHOOK 环境变量未设置，飞书推送将不可用")

# 从配置文件加载预警条件
ALERTS: Dict[str, Dict[str, Any]] = config.alerts

# 从配置文件加载交易时间常量
A_SHARE_MARKET_OPEN_HOUR = config.a_share_open_hour
A_SHARE_MARKET_OPEN_MINUTE = config.a_share_open_minute
A_SHARE_MARKET_MORNING_END_HOUR = config.a_share_morning_end_hour
A_SHARE_MARKET_MORNING_END_MINUTE = config.a_share_morning_end_minute
A_SHARE_MARKET_AFTERNOON_START_HOUR = config.a_share_afternoon_start_hour
A_SHARE_MARKET_AFTERNOON_END_HOUR = config.a_share_afternoon_end_hour

FUTURES_MARKET_OPEN_HOUR = config.futures_open_hour
FUTURES_MARKET_MORNING_END_HOUR = config.futures_morning_end_hour
FUTURES_MARKET_MORNING_END_MINUTE = config.futures_morning_end_minute
FUTURES_MARKET_AFTERNOON_START_HOUR = config.futures_afternoon_start_hour
FUTURES_MARKET_AFTERNOON_START_MINUTE = config.futures_afternoon_start_minute
FUTURES_MARKET_AFTERNOON_END_HOUR = config.futures_afternoon_end_hour

FUTURES_NIGHT_START_HOUR = config.futures_night_start_hour
FUTURES_NIGHT_END_HOUR = config.futures_night_end_hour

COOLDOWN_MINUTES = config.cooldown_minutes   # 同一品种同一预警冷却时间


class AlertCooldownManager:
    """管理预警冷却时间的类，避免全局可变状态"""

    def __init__(self, cooldown_minutes: int = 5):
        self._cooldown_seconds = cooldown_minutes * 60
        self._last_alert_time: Dict[str, float] = {}

    def can_alert(self, key: str) -> bool:
        """检查是否可以发送预警"""
        if key not in self._last_alert_time:
            return True
        elapsed = time.time() - self._last_alert_time[key]
        return elapsed > self._cooldown_seconds

    def record_alert(self, key: str) -> None:
        """记录预警时间"""
        self._last_alert_time[key] = time.time()


# 全局实例
cooldown_manager = AlertCooldownManager(COOLDOWN_MINUTES)


def is_a_share_trading_time(hour: int, minute: int, weekday: int) -> bool:
    """判断是否在 A 股交易时间内"""
    if weekday >= 5:  # 周末
        return False

    # 上午 9:30-11:30
    if hour == A_SHARE_MARKET_OPEN_HOUR and minute >= A_SHARE_MARKET_OPEN_MINUTE:
        return True
    if A_SHARE_MARKET_OPEN_HOUR < hour < A_SHARE_MARKET_MORNING_END_HOUR:
        return True
    if hour == A_SHARE_MARKET_MORNING_END_HOUR and minute <= A_SHARE_MARKET_MORNING_END_MINUTE:
        return True

    # 下午 13:00-15:00
    if A_SHARE_MARKET_AFTERNOON_START_HOUR <= hour < A_SHARE_MARKET_AFTERNOON_END_HOUR:
        return True

    return False


def is_futures_trading_time(hour: int, minute: int, weekday: int) -> bool:
    """判断是否在期货交易时间内"""
    if weekday >= 5:  # 周末
        return False

    # 白天 9:00-11:30
    if FUTURES_MARKET_OPEN_HOUR <= hour < FUTURES_MARKET_MORNING_END_HOUR:
        return True
    if hour == FUTURES_MARKET_MORNING_END_HOUR and minute <= FUTURES_MARKET_MORNING_END_MINUTE:
        return True

    # 下午 13:30-15:00
    if hour == FUTURES_MARKET_AFTERNOON_START_HOUR and minute >= FUTURES_MARKET_AFTERNOON_START_MINUTE:
        return True
    if FUTURES_MARKET_AFTERNOON_START_HOUR < hour < FUTURES_MARKET_AFTERNOON_END_HOUR:
        return True

    return False


def is_futures_night_trading_time(hour: int, weekday: int) -> bool:
    """判断是否在期货夜盘交易时间内"""
    # 当日 21:00 之后
    if weekday < 5 and hour >= FUTURES_NIGHT_START_HOUR:
        return True
    # 次日凌晨 0:00-2:30
    if weekday <= 5 and hour <= FUTURES_NIGHT_END_HOUR:
        return True

    return False


def get_trading_status() -> tuple[bool, bool]:
    """分别判断是否在 A 股和期货的交易时间内"""
    now = datetime.now()
    weekday = now.weekday()
    hour = now.hour
    minute = now.minute

    is_a_share = is_a_share_trading_time(hour, minute, weekday)
    is_future = is_futures_trading_time(hour, minute, weekday)

    # 夜盘跨天处理
    if is_futures_night_trading_time(hour, weekday):
        is_future = True

    return is_a_share, is_future


def send_feishu(message: str) -> None:
    """发送到飞书"""
    if not FEISHU_WEBHOOK:
        logger.warning("飞书 webhook 未配置，跳过推送")
        return

    payload = {
        "msg_type": "text",
        "content": {"text": message}
    }
    try:
        response = requests.post(FEISHU_WEBHOOK, json=payload, timeout=5)
        response.raise_for_status()
        logger.info("已推送到飞书")
    except requests.exceptions.Timeout:
        logger.error("飞书推送超时")
    except requests.exceptions.RequestException as e:
        logger.error(f"飞书推送失败：{e}")
    except Exception as e:
        logger.error(f"发送错误：{e}")


def trigger_alert(
    code: str,
    name: str,
    price: float,
    change_pct: Optional[float],
    rsi: Optional[float],
    turnover_rate: Optional[float] = None,
    volume_ratio: Optional[float] = None
) -> None:
    """核心预警逻辑"""
    trigger = False
    reason = ""
    cfg = ALERTS.get(code, {})

    if cfg.get("price_above") and price >= cfg["price_above"]:
        trigger = True
        reason = f"价格突破 {cfg['price_above']}！当前 {price}"
    elif cfg.get("change_pct_above") and change_pct is not None and change_pct >= cfg["change_pct_above"]:
        trigger = True
        reason = f"涨跌幅 {change_pct:.2f}% 超标！"
    elif cfg.get("rsi_over") and rsi is not None and rsi >= cfg["rsi_over"]:
        trigger = True
        reason = f"RSI 超买 {rsi:.1f}！"
    elif cfg.get("rsi_under") and rsi is not None and rsi <= cfg["rsi_under"]:
        trigger = True
        reason = f"RSI 超卖 {rsi:.1f}！"
    elif cfg.get("turnover_over") and turnover_rate is not None and turnover_rate >= cfg["turnover_over"]:
        trigger = True
        reason = f"换手率异常放大：{turnover_rate:.2f}%！"
    elif cfg.get("vol_ratio_over") and volume_ratio is not None and volume_ratio >= cfg["vol_ratio_over"]:
        trigger = True
        reason = f"量比异常放大：{volume_ratio:.2f}！"

    # 冷却检查
    key = f"{code}_alert"
    if trigger and cooldown_manager.can_alert(key):
        pct_str = f"{change_pct:.2f}%" if change_pct is not None else "N/A"
        turnover_str = f"{turnover_rate:.2f}%" if turnover_rate is not None else "N/A"
        vol_ratio_str = f"{volume_ratio:.2f}" if volume_ratio is not None else "N/A"
        msg = (
            f"🚨 **{name}（{code}）警报！**\n"
            f"最新价：{price} | 涨跌幅：{pct_str}\n"
            f"换手率：{turnover_str} | 量比：{vol_ratio_str}\n"
            f"原因：{reason}\n"
            f"时间：{datetime.now().strftime('%H:%M:%S')}"
        )
        send_feishu(msg)
        cooldown_manager.record_alert(key)


def get_a_share_data(code: str) -> Optional[Dict[str, Any]]:
    """获取 A 股行情数据"""
    try:
        df = ak.stock_zh_a_spot_em()

        # 列名映射，增强容错性
        column_mapping = {
            '代码': 'code',
            '名称': 'name',
            '最新价': 'price',
            '涨跌幅': 'change_pct',
            '换手率': 'turnover_rate',
            '量比': 'volume_ratio'
        }

        # 重命名DataFrame列，如果列不存在则跳过
        df = df.rename(columns={k: v for k, v in column_mapping.items() if k in df.columns})

        # 检查必需的列是否存在
        required_columns = ['code', 'name', 'price']
        for col in required_columns:
            if col not in df.columns:
                logger.error(f"缺少必需的列：{col}")
                return None

        df['code'] = df['code'].astype(str).str.strip()

        row = df[df['code'] == code]
        if row.empty:
            logger.warning(f"未找到股票 {code} 的数据")
            return None

        row = row.iloc[0]
        return {
            "name": row['name'],
            "price": float(row['price']),
            "change_pct": float(row['change_pct']) if 'change_pct' in row and pd.notna(row['change_pct']) else None,
            "turnover_rate": float(row['turnover_rate']) if 'turnover_rate' in row and pd.notna(row['turnover_rate']) else None,
            "volume_ratio": float(row['volume_ratio']) if 'volume_ratio' in row and pd.notna(row['volume_ratio']) else None
        }
    except Exception as e:
        logger.error(f"A 股数据获取异常 ({code}): {e}")
        return None


def get_a_share_rsi(code: str, prefix: str) -> Optional[float]:
    """获取 A 股 RSI 指标"""
    try:
        hist = ak.stock_zh_a_minute(
            symbol=f"{prefix}{code}",
            period="1"
        )
        if len(hist) < 14:
            return None

        rsi_series = ta.rsi(hist['收盘'], length=14)
        if rsi_series.empty or pd.isna(rsi_series.iloc[-1]):
            return None
        return float(rsi_series.iloc[-1])
    except Exception as e:
        logger.error(f"A 股 RSI 计算异常 ({code}): {e}")
        return None


def get_futures_data(code: str) -> Optional[Dict[str, Any]]:
    """获取期货行情数据"""
    try:
        hist = ak.futures_zh_minute_sina(symbol=code, period="1")
        if hist.empty:
            logger.warning(f"期货 {code} 数据为空")
            return None

        last_row = hist.iloc[-1]
        price = float(last_row['close'])

        # 计算涨跌幅（相对于昨日收盘价）
        change_pct: Optional[float] = None
        if len(hist) >= 2:
            try:
                prev_close = float(hist.iloc[-2]['close'])
                if prev_close > 0:
                    change_pct = ((price - prev_close) / prev_close) * 100
            except Exception as e:
                logger.warning(f"期货涨跌幅计算失败 ({code}): {e}")

        # 计算 RSI
        rsi: Optional[float] = None
        if len(hist) >= 14:
            try:
                hist_copy = hist.copy()
                hist_copy['rsi'] = ta.rsi(hist_copy['close'].astype(float), length=14)
                rsi_val = hist_copy['rsi'].iloc[-1]
                if pd.notna(rsi_val):
                    rsi = float(rsi_val)
            except Exception as e:
                logger.warning(f"期货 RSI 计算失败 ({code}): {e}")

        return {
            "name": code.upper(),
            "price": price,
            "change_pct": change_pct,
            "rsi": rsi
        }
    except Exception as e:
        logger.error(f"期货数据获取异常 ({code}): {e}")
        return None


def check_a_share_alerts() -> None:
    """检查 A 股预警"""
    if not A_STOCKS:
        return

    try:
        for code in A_STOCKS:
            data = get_a_share_data(code)
            if data is None:
                continue

            rsi = get_a_share_rsi(code, "sh" if code.startswith("6") else "sz")

            trigger_alert(
                code=code,
                name=data["name"],
                price=data["price"],
                change_pct=data["change_pct"],
                rsi=rsi,
                turnover_rate=data.get("turnover_rate"),
                volume_ratio=data.get("volume_ratio")
            )
    except Exception as e:
        logger.error(f"A 股预警检查失败：{e}")


def check_futures_alerts() -> None:
    """检查期货预警"""
    if not FUTURES:
        return

    try:
        for code in FUTURES:
            data = get_futures_data(code)
            if data is None:
                continue

            trigger_alert(
                code=code,
                name=data["name"],
                price=data["price"],
                change_pct=data["change_pct"],
                rsi=data.get("rsi")
            )
    except Exception as e:
        logger.error(f"期货预警检查失败：{e}")


def check_alerts() -> None:
    """主检查函数"""
    is_a_share, is_future = get_trading_status()

    if not is_a_share and not is_future:
        logger.info("当前非交易时间，等待盘中...")
        return

    logger.info(f"正在检查行情... (A 股：{is_a_share}, 期货：{is_future})")

    if is_a_share:
        check_a_share_alerts()

    if is_future:
        check_futures_alerts()


def send_top_sector_fund_flow() -> None:
    """获取并在 15:30 推送资金流入最大的 5 个板块"""
    # 仅在工作日发送（周一=0，周五=4）
    if datetime.now().weekday() >= 5:
        logger.info("周末非交易日，跳过板块资金报告。")
        return

    logger.info("正在获取并生成 15:30 行业资金流向排名...")
    try:
        df = ak.stock_fund_flow_industry(symbol="即时")

        # 尝试匹配列名，以防版本间略有差异
        # 列名映射，增强容错性
        column_mapping = {
            '行业': 'industry',
            '今日主力净流入 - 净额': 'net_inflow',
            '今日涨跌幅': 'change_pct',
            '主力净流入最大股': 'top_stock'
        }

        # 重命名 DataFrame 列
        df = df.rename(columns={k: v for k, v in column_mapping.items() if k in df.columns})

        # 检查必需的列是否存在
        if 'industry' not in df.columns or 'net_inflow' not in df.columns:
            logger.error("缺少必需的列（行业或净流入），跳过推送")
            return

        # 将净流入强转为浮点数并降序排序取前五名
        df['net_inflow'] = pd.to_numeric(df['net_inflow'], errors='coerce')
        top5_df = df.sort_values(by='net_inflow', ascending=False).head(5)

        msg_lines = ["🏆 **今日收盘资金流入 Top5 行业/板块** 🏆\n"]

        for idx, row in top5_df.iterrows():
            industry = row.get('industry', "未知")
            # 转换成亿为单位
            inflow_val = row.get('net_inflow', 0)
            inflow_yi = inflow_val / 100000000.0 if inflow_val else 0.0

            change_pct = row.get('change_pct', 0)
            top_stock = row.get('top_stock', "-")

            msg_lines.append(
                f"**{industry}** | 流入: {inflow_yi:.2f}亿 | 涨跌: {change_pct}% | 领头羊: {top_stock}"
            )
            
        msg_lines.append(f"\n时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
        final_msg = "\n".join(msg_lines)
        
        send_feishu(final_msg)
        logger.info("前 5 版块资金流入报告推送成功。")
        
    except Exception as e:
        logger.error(f"获取/发送行业资金流向排名失败: {e}")


# ================== 定时任务 ==================
if __name__ == "__main__":
    logger.info("A 股及期货监控脚本启动... 每 30 秒检查一次")
    check_alerts()  # 启动时先立刻执行一次，不用等 30 秒
    schedule.every(30).seconds.do(check_alerts)
    
    # 每天 15:30 播报资金流入板块数据
    schedule.every().day.at("15:30").do(send_top_sector_fund_flow)

    while True:
        schedule.run_pending()
        time.sleep(1)
