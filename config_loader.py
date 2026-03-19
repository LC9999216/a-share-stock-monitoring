"""配置加载模块 - 从 config.json 加载监控配置"""

import json
import os
from typing import Dict, Any, Optional


class Config:
    """配置加载类，从 JSON 文件加载所有配置项"""

    def __init__(self, config_path: Optional[str] = None):
        """
        初始化配置加载器

        Args:
            config_path: 配置文件路径，默认为当前目录的 config.json
        """
        if config_path is None:
            config_path = os.path.join(os.path.dirname(__file__), 'config.json')

        self._config_path = config_path
        self._config = self._load_config()

    def _load_config(self) -> Dict[str, Any]:
        """加载 JSON 配置文件"""
        try:
            with open(self._config_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            raise FileNotFoundError(f"配置文件未找到：{self._config_path}")
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON 格式错误：{e}")

    def reload(self) -> None:
        """重新加载配置文件（支持热更新）"""
        self._config = self._load_config()

    # ===== A 股和期货监控列表 =====
    @property
    def a_stocks(self) -> list:
        """获取 A 股监控列表"""
        return self._config.get('a_stocks', [])

    @property
    def futures(self) -> list:
        """获取期货监控列表"""
        return self._config.get('futures', [])

    # ===== 预警配置 =====
    @property
    def alerts(self) -> Dict[str, Dict[str, Any]]:
        """获取所有预警配置"""
        return self._config.get('alerts', {})

    def get_alert_config(self, code: str) -> Dict[str, Any]:
        """获取特定品种的预警配置"""
        return self._config.get('alerts', {}).get(code, {})

    # ===== 冷却时间 =====
    @property
    def cooldown_minutes(self) -> int:
        """获取预警冷却时间（分钟）"""
        return self._config.get('cooldown_minutes', 5)

    # ===== 交易时间配置 - A 股 =====
    @property
    def a_share_open_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('a_share', {}).get('open_hour', 9)

    @property
    def a_share_open_minute(self) -> int:
        return self._config.get('trading_hours', {}).get('a_share', {}).get('open_minute', 30)

    @property
    def a_share_morning_end_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('a_share', {}).get('morning_end_hour', 11)

    @property
    def a_share_morning_end_minute(self) -> int:
        return self._config.get('trading_hours', {}).get('a_share', {}).get('morning_end_minute', 30)

    @property
    def a_share_afternoon_start_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('a_share', {}).get('afternoon_start_hour', 13)

    @property
    def a_share_afternoon_end_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('a_share', {}).get('afternoon_end_hour', 15)

    # ===== 交易时间配置 - 期货 =====
    @property
    def futures_open_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('open_hour', 9)

    @property
    def futures_morning_end_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('morning_end_hour', 11)

    @property
    def futures_morning_end_minute(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('morning_end_minute', 30)

    @property
    def futures_afternoon_start_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('afternoon_start_hour', 13)

    @property
    def futures_afternoon_start_minute(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('afternoon_start_minute', 30)

    @property
    def futures_afternoon_end_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('afternoon_end_hour', 15)

    @property
    def futures_night_start_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('night_start_hour', 21)

    @property
    def futures_night_end_hour(self) -> int:
        return self._config.get('trading_hours', {}).get('futures', {}).get('night_end_hour', 2)


# 全局配置实例
config = Config()
