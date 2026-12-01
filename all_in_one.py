from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
import os
import re
import sys
import textwrap
import time
import urllib.parse
from bs4 import BeautifulSoup
import matplotlib
matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import pandas as pd
import requests

# ==========================================
# 1. LINE Messaging API 與 Brave Search 設定區
# ==========================================
LINE_CONFIG = {
    "enabled": True,
    "channel_access_token": os.environ.get("LINE_TOKEN", "").strip(),
    "user_id": os.environ.get("LINE_USER_ID", "").strip(),
}

BRAVE_CONFIG = {
    "api_key": os.environ.get("BRAVE_API_KEY", "").strip(),
}

MAX_ARTICLE_AGE_HOURS = 24
ALWAYS_SEND_DASHBOARD_ON_NEW = True
ALERT_THRESHOLD = 2

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ==========================================
# 2. 三專案獨立設定（中華電信 vs 中華電信抽獎 vs Threads 脆）
# ==========================================
LOTTERY_TOPIC_TERMS = [
    "抽獎", "個資外洩", "個資事件", "資安事件", "未授權存取", "駭客攻擊",
    "123262", "0911517964", "簡訊", "抽獎活動", "贈獎活動", "求償", "賠償",
    "補償", "個資法", "4.6萬", "個資", "資安", "贈獎", "外洩",
]

PROFILES = [
    {
        "id": "cht",
        "name": "中華電信",
        "csv_file": os.path.join(BASE_DIR, "cht_all_platforms.csv"),
        "dash_img": "dashboard.png",
        "alert_img": "alert_card.png",
        "state_file": os.path.join(BASE_DIR, "last_run_state_cht.json"),
        "must_contain": ["中華電信", "中華電", "hinet", "光世代", "mod", "hami"],
        "topic_must_contain": [],
        "allow_lottery_words": False,
        "show_all_in_line": False,
        "ptt_targets": [
            ("MobileComm", "PTT 行動通訊", "中華電信", 2, False),
            ("Broad_Band", "PTT 光世代固網", "", 1, False),
            ("MOD", "PTT MOD影視", "", 1, False),
        ],
        "news_query": "中華電信 (斷線 OR 故障 OR 異常 OR 塞車 OR 訊號 OR 系統)",
        "rss_social_targets": [
            ("Dcard", "中華電信 site:dcard.tw"),
            ("Mobile01", "中華電信 site:mobile01.com"),
        ],
        "brave_threads_queries": [],
    },
    {
        "id": "lottery",
        "name": "中華電信抽獎",
        "csv_file": os.path.join(BASE_DIR, "cht_lottery_all_platforms.csv"),
        "dash_img": "dashboard_lottery.png",
        "alert_img": "alert_card_lottery.png",
        "state_file": os.path.join(BASE_DIR, "last_run_state_lottery.json"),
        "must_contain": ["中華電信", "中華電", "123262", "0911517964"],
        "topic_must_contain": LOTTERY_TOPIC_TERMS,
        "allow_lottery_words": True,
        "show_all_in_line": False,
        "ptt_targets": [
            ("MobileComm", "PTT 行動通訊", "中華電信", 2, True),
            ("Gossiping", "PTT 八卦板", "中華電信", 2, True),
        ],
        "news_query": (
            '("中華電信抽獎" OR "中華電信個資外洩" OR "中華電信個資事件" OR "中華電信資安事件"'
            ' OR "中華電信未授權存取" OR "中華電信駭客攻擊" OR "中華電信123262" OR "中華電信0911517964"'
            ' OR "中華電信簡訊" OR "中華電信抽獎活動" OR "中華電信贈獎活動" OR "中華電信求償"'
            ' OR "中華電信賠償" OR "中華電信補償")'
        ),
        "rss_social_targets": [
            (
                "Dcard",
                '("中華電信抽獎" OR "中華電信個資" OR "中華電信資安" OR "123262" OR "0911517964" OR "中華電信簡訊" OR "中華電信求償" OR "中華電信賠償" OR "中華電信補償") site:dcard.tw',
            ),
            (
                "Mobile01",
                '("中華電信抽獎" OR "中華電信個資" OR "中華電信資安" OR "123262" OR "0911517964" OR "中華電信簡訊" OR "中華電信求償" OR "中華電信賠償" OR "中華電信補償") site:mobile01.com',
            ),
        ],
        "brave_threads_queries": [],
    },
    {
        "id": "threads",
        "name": "Threads 脆輿情",
        "csv_file": os.path.join(BASE_DIR, "cht_threads_all_platforms.csv"),
        "dash_img": "dashboard_threads.png",
        "alert_img": "alert_card_threads.png",
        "state_file": os.path.join(BASE_DIR, "last_run_state_threads.json"),
        "must_contain": ["中華電信", "中華電", "種花", "cht", "hinet", "光世代", "123262", "0911517964"],
        "topic_must_contain": [],
        "allow_lottery_words": True,
        "show_all_in_line": True,
        "ptt_targets": [],
        "news_query": "",
        "rss_social_targets": [],
        "brave_threads_queries": [
            "中華電信 site:threads.com",
            "中華電信 site:threads.net",
        ],
    },
]

# ==========================================
# 3. 客服進線爆量分類字典 & 過濾器
# ==========================================
CATEGORY_KEYWORDS = {
    "個資/資安/抽獎簡訊": [
        "中華電信抽獎", "中華電信個資外洩", "中華電信個資事件", "中華電信資安事件",
        "中華電信未授權存取", "中華電信駭客攻擊", "中華電信123262", "中華電信0911517964",
        "中華電信簡訊", "中華電信抽獎活動", "中華電信贈獎活動", "中華電信求償", "中華電信賠償",
        "個資外洩", "個資事件", "資安事件", "未授權存取", "駭客攻擊", "駭客",
        "123262", "0911517964", "抽獎活動", "贈獎活動", "求償", "賠償", "補償",
        "個資法", "4.6萬", "外洩", "抽獎",
    ],
    "區域/骨幹斷網": [
        "斷線", "斷網", "沒訊號", "無訊號", "網速慢", "很慢", "變慢", "卡頓",
        "連不上", "故障", "當機", "基地台", "收訊差", "ping高", "不穩", "瞬斷",
        "障礙", "亮紅燈", "紅燈", "沒網路", "無網路", "掛掉", "癱瘓", "海纜",
        "連外", "dns", "中華炸了", "中華掛了", "無法撥出", "轉圈圈", "全掛",
    ],
    "帳務/簡訊/App異常": [
        "帳單異常", "多扣", "重複扣款", "退費", "收不到簡訊", "簡訊收不到",
        "收不到驗證碼", "otp", "驗證碼", "app進不去", "app閃退", "登入失敗",
        "無法登入", "系統維護", "客服打不通", "系統異常", "被盜刷", "小額付款異常",
    ],
    "轉播/活動塞車": [
        "轉播卡頓", "黑畫面", "無法觀看", "登不進去", "搶票塞車", "序號無法兌換",
        "lag", "延遲", "轉播斷線", "看不了",
    ],
    "資費/續約/攜碼潮": [
        "499", "599", "699", "999", "1399", "攜碼", "np", "違約金",
        "退傭", "限速", "雙11", "門市排隊", "解約", "資費爭議",
    ],
}

BASE_NOISE_KEYWORDS = [
    "現貨", "配件齊全", "二手", "自售", "出售", "快充", "保護貼", "手機殼",
    "充電頭", "行動電源", "徵求", "開箱", "評測", "代購", "團購",
    "回饋", "懶人包", "點數", "年終", "開賣", "預購", "徵 ", "合購", "共享",
]

REGION_KEYWORDS = {
    "台北/新北": ["台北", "臺北", "新北", "雙北", "板橋", "三重", "中和", "永和", "新莊", "新店", "淡水", "汐止", "內湖", "信義", "大安", "士林", "北投", "天母", "林口", "北車", "西門", "內科", "南軟", "台大", "政大", "師大", "輔大", "淡江"],
    "桃園": ["桃園", "中壢", "平鎮", "八德", "蘆竹", "龜山", "楊梅", "龍潭", "青埔", "中央大學", "中原"],
    "新竹/苗栗": ["新竹", "竹北", "竹科", "苗栗", "頭份", "竹南", "清大", "交大", "陽明交大"],
    "台中": ["台中", "臺中", "西屯", "北屯", "南屯", "豐原", "大里", "太平", "沙鹿", "中科", "七期", "逢甲", "一中", "東海", "中興"],
    "彰化/南投": ["彰化", "員林", "南投", "草屯", "埔里", "彰師大"],
    "雲林/嘉義": ["雲林", "斗六", "虎尾", "嘉義", "民雄", "中正大學", "虎科"],
    "台南": ["台南", "臺南", "永康", "安南", "東區", "善化", "新營", "安平", "南科", "成大", "南臺"],
    "高雄": ["高雄", "左營", "三民", "鳳山", "鼓山", "楠梓", "前鎮", "苓雅", "小港", "岡山", "仁武", "美術館", "巨蛋", "亞灣", "駁二", "中山大學", "高醫", "高科"],
    "屏東": ["屏東", "潮州", "東港", "恆春", "屏科"],
    "宜花東/離島": ["宜蘭", "羅東", "花蓮", "台東", "臺東", "澎湖", "金門", "馬祖", "東華"],
}

GEOIP_CITY_MAP = {
    "taipei": "台北/新北",
    "new taipei": "台北/新北",
    "keelung": "台北/新北",
    "taoyuan": "桃園",
    "hsinchu": "新竹/苗栗",
    "miaoli": "新竹/苗栗",
    "taichung": "台中",
    "changhua": "彰化/南投",
    "nantou": "彰化/南投",
    "yunlin": "雲林/嘉義",
    "chiayi": "雲林/嘉義",
    "tainan": "台南",
    "kaohsiung": "高雄",
    "pingtung": "屏東",
    "yilan": "宜花東/離島",
    "hualien": "宜花東/離島",
    "taitung": "宜花東/離島",
    "penghu": "宜花東/離島",
    "kinmen": "宜花東/離島",
}

OFFLINE_IP_PREFIX_MAP = {
    "111.71.": "行動網段(北區)",
    "223.136.": "行動網段(北區)",
    "223.137.": "行動網段(北區)",
    "223.138.": "行動網段(中區)",
    "223.139.": "行動網段(南區)",
    "42.72.": "行動網段(北區)",
    "42.73.": "行動網段(北區)",
    "42.74.": "行動網段(南區)",
    "42.75.": "行動網段(南區)",
    "42.76.": "行動網段(中區)",
    "42.77.": "行動網段(南區)",
    "114.32.": "台北/新北",
    "114.34.": "台北/新北",
    "114.35.": "高雄",
    "114.36.": "台北/新北",
    "114.40.": "台南",
    "114.41.": "台中",
    "114.42.": "台北/新北",
    "114.43.": "桃園",
    "114.44.": "台北/新北",
    "114.45.": "台北/新北",
    "114.46.": "台中",
    "114.47.": "高雄",
    "1.160.": "台北/新北",
    "1.161.": "台北/新北",
    "1.162.": "台北/新北",
    "1.163.": "桃園",
    "1.164.": "台北/新北",
    "1.165.": "台中",
    "1.168.": "台中",
    "1.169.": "新竹/苗栗",
    "1.170.": "台中",
    "1.171.": "台北/新北",
    "1.172.": "高雄",
    "1.173.": "台南",
    "1.174.": "高雄",
    "1.175.": "台南",
    "36.224.": "台北/新北",
    "36.225.": "台北/新北",
    "36.226.": "台北/新北",
    "36.227.": "桃園",
    "36.228.": "新竹/苗栗",
    "36.229.": "台北/新北",
    "36.230.": "台北/新北",
    "36.231.": "台北/新北",
    "36.232.": "台中",
    "36.233.": "台中",
    "36.234.": "台中",
    "36.235.": "彰化/南投",
    "36.236.": "高雄",
    "36.237.": "台南",
    "36.238.": "高雄",
    "36.239.": "台南",
}

SERVICE_KEYWORDS = {
    "抽獎/個資/簡訊事件": [
        "中華電信抽獎", "個資外洩", "個資事件", "資安事件", "未授權存取", "駭客攻擊",
        "123262", "0911517964", "中華電信簡訊", "抽獎活動", "贈獎活動", "求償", "賠償",
        "補償", "個資法", "外洩", "抽獎", "個資", "資安",
    ],
    "光世代/固網": ["光世代", "固網", "寬頻", "小烏龜", "數據機", "wifi", "家裡網路", "家用", "光纖", "pppoe"],
    "行動網路(4G/5G)": ["行動", "5g", "4g", "手機網路", "門號", "基地台", "訊號", "volte", "漫遊", "無法撥出"],
    "MOD/Hami影音": ["mod", "hami", "hamivideo", "機上盒", "愛爾達", "轉播"],
    "國際海纜/連外": ["海纜", "連外", "國外網站", "延遲", "ping", "遊戲", "海底電纜"],
}

IP_LOCATION_CACHE = {}


def lookup_single_ip(ip):
    if not ip:
        return ""
    if ip in IP_LOCATION_CACHE:
        return IP_LOCATION_CACHE[ip]

    for prefix, region in OFFLINE_IP_PREFIX_MAP.items():
        if ip.startswith(prefix):
            IP_LOCATION_CACHE[ip] = region
            return region

    try:
        res = requests.get(f"https://ipwho.is/{ip}", timeout=4)
        if res.status_code == 200:
            data = res.json()
            if data.get("success") and data.get("country_code") == "TW":
                city_raw = f"{data.get('city', '')} {data.get('region', '')}".lower()
                for geo_key, tw_region in GEOIP_CITY_MAP.items():
                    if geo_key in city_raw:
                        IP_LOCATION_CACHE[ip] = tw_region
                        return tw_region
                IP_LOCATION_CACHE[ip] = "台灣(未分縣市)"
                return "台灣(未分縣市)"
    except Exception:
        pass

    IP_LOCATION_CACHE[ip] = ""
    return ""


def resolve_ips_to_regions(ip_list):
    resolved = []
    online_queries = 0
    for ip in ip_list:
        if ip in IP_LOCATION_CACHE:
            reg = IP_LOCATION_CACHE[ip]
        else:
            is_offline = any(ip.startswith(p) for p in OFFLINE_IP_PREFIX_MAP)
            if is_offline or online_queries < 15:
                if not is_offline:
                    online_queries += 1
                reg = lookup_single_ip(ip)
            else:
                reg = ""
        if reg:
            resolved.append(reg)
    return resolved


def get_tw_now():
    return datetime.now(timezone(timedelta(hours=8)))


def parse_to_tw_datetime(date_str):
    if not date_str or pd.isna(date_str):
        return None
    s = str(date_str).strip()
    tw_tz = timezone(timedelta(hours=8))

    try:
        dt_iso = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt_iso.tzinfo is None:
            dt_iso = dt_iso.replace(tzinfo=timezone.utc)
        return dt_iso.astimezone(tw_tz)
    except Exception:
        pass

    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(tw_tz)
    except Exception:
        pass

    try:
        dt_naive = datetime.strptime(s, "%a %b %d %H:%M:%S %Y")
        return dt_naive.replace(tzinfo=tw_tz)
    except Exception:
        pass

    try:
        dt_naive = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        return dt_naive.replace(tzinfo=tw_tz)
    except Exception:
        pass

    return None


def configure_chinese_font():
    font_candidates = [
        "Noto Sans CJK TC",
        "Noto Sans CJK JP",
        "Microsoft JhengHei",
        "PingFang TC",
        "SimHei",
    ]
    available_fonts = {f.name for f in fm.fontManager.ttflist}
    for font_name in font_candidates:
        if font_name in available_fonts:
            plt.rcParams["font.sans-serif"] = [font_name]
            break
    plt.rcParams["axes.unicode_minus"] = False


def extract_hotspots(df_target):
    region_counter = Counter()
    service_counter = Counter()

    for _, row in df_target.iterrows():
        title = str(row.get("文章標題", ""))
        summary = str(row.get("內文摘要", ""))
        if summary == "（請點擊連結查看完整貼文）":
            summary = ""
        text = f"{title} {summary}".lower()

        for region, kws in REGION_KEYWORDS.items():
            hits = sum(text.count(kw.lower()) for kw in kws)
            if hits > 0:
                region_counter[region] += hits

        for service, kws in SERVICE_KEYWORDS.items():
            hits = sum(text.count(kw.lower()) for kw in kws)
            if hits > 0:
                service_counter[service] += hits

        ip_match = re.search(r"【IP定位】([^\n]+)", summary)
        if ip_match:
            ip_parts = ip_match.group(1).split("、")
            for part in ip_parts:
                if ":" in part:
                    reg_name, cnt_str = part.split(":", 1)
                    if cnt_str.isdigit():
                        region_counter[reg_name] += int(cnt_str)

    region_str = (
        "、".join([f"{k}({v}次)" for k, v in region_counter.most_common(3)])
        if region_counter
        else "無單一縣市集中（未註明地點）"
    )
    service_str = (
        "、".join([f"{k}({v}次)" for k, v in service_counter.most_common(3)])
        if service_counter
        else "未明確指明單一業務"
    )
    return region_str, service_str


def generate_dashboards(df_all, new_count, alert_count, last_1h_count, keyword, dash_img_path, alert_img_path):
    configure_chinese_font()

    is_emergency = alert_count >= ALERT_THRESHOLD or last_1h_count >= 2
    bg_color = "#FEF2F2" if is_emergency else "#F4F6F9"
    title_color = "#991B1B" if is_emergency else "#1E293B"
    title_prefix = "🚨 【客服爆量異常警戒】" if is_emergency else "📊 "
    now_dt = get_tw_now()
    now_str = now_dt.strftime("%Y-%m-%d %H:%M")
    today_date_str = now_dt.strftime("%Y-%m-%d")

    fig1 = plt.figure(figsize=(12, 6.8), dpi=160, facecolor=bg_color)
    fig1.suptitle(
        f"{title_prefix}【{keyword}】客服爆量歸因戰情室（圖 1/2）",
        fontsize=20,
        fontweight="bold",
        color=title_color,
        y=0.95,
    )

    kpi_specs = [
        ("今日累積聲量", f"{len(df_all)} 篇", "#2563EB", 0.18),
        ("⚡ 近 1 小時新動態", f"{last_1h_count}
