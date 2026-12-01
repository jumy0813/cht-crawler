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
# 1. LINE Messaging API 與 Apify 設定區
# ==========================================
LINE_CONFIG = {
    "enabled": True,
    "channel_access_token": os.environ.get("LINE_TOKEN", "").strip(),
    "user_id": os.environ.get("LINE_USER_ID", "").strip(),
}

APIFY_CONFIG = {
    "token": os.environ.get("APIFY_TOKEN", "").strip(),
    "actor_id": os.environ.get("APIFY_THREADS_ACTOR_ID", "automation-lab~threads-scraper").strip(),
    # 單次抓取上限 30 篇，確保 14～48 小時內的個人脆文不會被擠掉
    "max_items_per_query": 30,
}

# 自動過濾新聞媒體與系統機器人帳號，確保推播聚焦在「一般個人網友貼文」
MEDIA_HANDLE_KEYWORDS = [
    "news", "ettoday", "setn", "tvbs", "udn", "ltn", "chinatimes",
    "ebc", "ftv", "cts", "ttv", "cna", "storm", "mirror", "nownews",
    "nextapple", "mnewstw", "ptsnews", "bnext", "cw.com", "businessweekly",
    "ctee", "moneyudn", "newtalk", "upmedia", "thenewslens", "twreporter",
    "meta.ai",
]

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
        "apify_threads_queries": [],
        "exclude_media_accounts": False,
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
        "apify_threads_queries": [],
        "exclude_media_accounts": False,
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
        "apify_threads_queries": [
            "中華電信",
        ],
        "exclude_media_accounts": True,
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


def parse_to_tw_datetime(date_val):
    if date_val is None or (isinstance(date_val, float) and pd.isna(date_val)):
        return None
    tw_tz = timezone(timedelta(hours=8))

    if isinstance(date_val, (int, float)):
        try:
            ts = float(date_val)
            if ts > 1e12:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(tw_tz)
        except Exception:
            return None

    s = str(date_val).strip()
    if not s:
        return None

    if re.fullmatch(r"\d{10,13}", s):
        try:
            ts = float(s)
            if ts > 1e12:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(tw_tz)
        except Exception:
            pass

    try:
        dt_naive = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        return dt_naive.replace(tzinfo=tw_tz)
    except Exception:
        pass

    if "T" in s:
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
        ("⚡ 近 1 小時新動態", f"{last_1h_count} 篇", "#D97706" if last_1h_count > 0 else "#059669", 0.50),
        (
            "異常/個資/斷網 (本次)",
            f"{alert_count} 篇",
            "#DC2626" if alert_count > 0 else "#475569",
            0.82,
        ),
    ]
    for label, value, color, x_pos in kpi_specs:
        fig1.text(x_pos, 0.84, label, ha="center", fontsize=11.5, color="#475569", fontweight="bold")
        fig1.text(x_pos, 0.775, value, ha="center", fontsize=23, color=color, fontweight="bold")

    fig1.text(
        0.93,
        0.025,
        f"統計區間：{today_date_str} 00:00 起 ｜ 更新時間：{now_str} (台灣時間)",
        ha="right",
        fontsize=10,
        color="#64748B",
    )

    if df_all.empty:
        fig1.text(0.5, 0.45, f"今日 00:00 至今尚無【{keyword}】相關新貼文", ha="center", fontsize=14, color="#94A3B8")
    else:
        ax1 = fig1.add_axes([0.15, 0.13, 0.33, 0.55], facecolor="white")
        exploded_cats = df_all["主題分類"].dropna().str.split(" / ").explode()
        cat_counts = exploded_cats.value_counts().sort_values(ascending=True)

        bar_colors = []
        for c in cat_counts.index:
            if c in ("區域/骨幹斷網", "個資/資安/抽獎簡訊"):
                bar_colors.append("#DC2626")
            elif c == "帳務/簡訊/App異常":
                bar_colors.append("#D97706")
            elif c == "轉播/活動塞車":
                bar_colors.append("#7C3AED")
            elif c == "資費/續約/攜碼潮":
                bar_colors.append("#059669")
            else:
                bar_colors.append("#64748B")

        bars = ax1.barh(cat_counts.index, cat_counts.values, color=bar_colors, height=0.55)
        ax1.set_title("今日進線原因分類統計", fontsize=13.5, fontweight="bold", color="#1E293B", pad=12)
        ax1.spines["top"].set_visible(False)
        ax1.spines["right"].set_visible(False)
        ax1.spines["left"].set_color("#CBD5E1")
        ax1.spines["bottom"].set_color("#CBD5E1")
        ax1.grid(axis="x", linestyle="--", alpha=0.4)
        for bar in bars:
            width = bar.get_width()
            ax1.text(
                width + max(cat_counts.values) * 0.02,
                bar.get_y() + bar.get_height() / 2,
                f"{int(width)}",
                va="center",
                fontsize=10.5,
                fontweight="bold",
                color="#334155",
            )
        ax1.set_xlim(0, max(cat_counts.values) * 1.22)

        ax2 = fig1.add_axes([0.55, 0.13, 0.38, 0.55], facecolor="white")
        hours_list = [(now_dt - timedelta(hours=i)).replace(minute=0, second=0, microsecond=0) for i in range(23, -1, -1)]
        hour_labels = [h.strftime("%H:%M") for h in hours_list]
        total_by_hour = {h: 0 for h in hours_list}
        alert_by_hour = {h: 0 for h in hours_list}

        for _, row in df_all.iterrows():
            dt = parse_to_tw_datetime(row.get("發布時間")) or parse_to_tw_datetime(row.get("抓取時間"))
            if dt:
                dt_hour = dt.replace(minute=0, second=0, microsecond=0)
                if dt_hour in total_by_hour:
                    total_by_hour[dt_hour] += 1
                    cat_val = str(row.get("主題分類", ""))
                    if any(k in cat_val for k in ["區域/骨幹斷網", "個資/資安/抽獎簡訊", "帳務/簡訊/App異常"]):
                        alert_by_hour[dt_hour] += 1

        y_total = [total_by_hour[h] for h in hours_list]
        y_alert = [alert_by_hour[h] for h in hours_list]

        ax2.plot(range(24), y_total, color="#3B82F6", linewidth=2.2, marker="o", markersize=4, label="全網總聲量")
        ax2.plot(range(24), y_alert, color="#DC2626", linewidth=2.8, marker="s", markersize=5, label="異常/個資/斷網")
        ax2.fill_between(range(24), y_alert, color="#FCA5A5", alpha=0.35)

        ax2.set_title("分時段異常暴增趨勢（抓突發高峰）", fontsize=13.5, fontweight="bold", color="#1E293B", pad=12)
        ax2.set_xticks(range(0, 24, 4))
        ax2.set_xticklabels([hour_labels[i] for i in range(0, 24, 4)], fontsize=9.5)
        ax2.yaxis.get_major_locator().set_params(integer=True)
        ax2.spines["top"].set_visible(False)
        ax2.spines["right"].set_visible(False)
        ax2.spines["left"].set_color("#CBD5E1")
        ax2.spines["bottom"].set_color("#CBD5E1")
        ax2.grid(axis="y", linestyle="--", alpha=0.4)
        ax2.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#E2E8F0", fontsize=10)

    plt.savefig(dash_img_path, bbox_inches="tight", facecolor=fig1.get_facecolor())
    plt.close(fig1)

    fig2 = plt.figure(figsize=(11, 7.6), dpi=160, facecolor=bg_color)
    fig2.suptitle(
        f"🚨 【{keyword}】進線異常熱點與即時時間軸（圖 2/2）",
        fontsize=19,
        fontweight="bold",
        color="#991B1B" if is_emergency else "#1E293B",
        y=0.955,
    )

    if not df_all.empty:
        mask_priority = df_all["主題分類"].astype(str).str.contains(
            "區域/骨幹斷網|個資/資安/抽獎簡訊|帳務/簡訊/App異常|轉播/活動塞車", na=False
        )
        priority_df = df_all[mask_priority]
        display_df = priority_df if not priority_df.empty else df_all
    else:
        priority_df = pd.DataFrame()
        display_df = pd.DataFrame()

    region_str, service_str = extract_hotspots(df_all if not df_all.empty else display_df)

    ax_top = fig2.add_axes([0.05, 0.71, 0.90, 0.18], facecolor="#FFF1F2")
    ax_top.set_xlim(0, 1)
    ax_top.set_ylim(0, 1)
    ax_top.set_xticks([])
    ax_top.set_yticks([])
    for spine in ax_top.spines.values():
        spine.set_edgecolor("#FCA5A5")
        spine.set_linewidth(1.5)

    region_wrapped = textwrap.shorten(f"📍 受災地區熱點（含發文/推文IP）： {region_str}", width=44, placeholder="...")
    service_wrapped = textwrap.shorten(f"📡 影響業務類別（含推文）： {service_str}", width=44, placeholder="...")

    ax_top.text(0.03, 0.70, region_wrapped, fontsize=12.5, fontweight="bold", color="#991B1B", va="center")
    ax_top.text(0.03, 0.28, service_wrapped, fontsize=12.5, fontweight="bold", color="#1E293B", va="center")

    ax_list = fig2.add_axes([0.05, 0.08, 0.90, 0.59], facecolor="white")
    ax_list.set_xlim(0, 1)
    ax_list.set_ylim(0, 1)
    ax_list.set_xticks([])
    ax_list.set_yticks([])
    for spine in ax_list.spines.values():
        spine.set_edgecolor("#CBD5E1")
        spine.set_linewidth(1.2)

    list_title = (
        "🕒 今日最新「異常 / 個資 / 障礙」貼文時間軸（Top 5）"
        if not priority_df.empty
        else "🕒 今日最新「全網討論」貼文時間軸（Top 5）"
    )
    ax_list.text(
        0.03,
        0.92,
        list_title,
        fontsize=13.5,
        fontweight="bold",
        color="#1E293B",
        va="center",
    )
    ax_list.plot([0.03, 0.97], [0.84, 0.84], color="#E2E8F0", linewidth=1.2)

    top5_rows = display_df.head(5)
    if top5_rows.empty:
        ax_list.text(
            0.5,
            0.45,
            f"✅ 今日 00:00 至今尚無【{keyword}】相關異常或新增討論。",
            ha="center",
            va="center",
            fontsize=13.5,
            color="#64748B",
        )
    else:
        y_slots = [0.73, 0.57, 0.41, 0.25, 0.09]
        for idx, (_, row) in enumerate(top5_rows.iterrows()):
            platform = str(row.get("平台分類", "未知平台")).replace(" (直抓完整版)", "")
            title = str(row.get("文章標題", "")).strip()
            dt = parse_to_tw_datetime(row.get("發布時間")) or parse_to_tw_datetime(row.get("抓取時間"))
            time_tag = dt.strftime("%H:%M") if dt else "--:--"

            if len(title) > 34:
                title = title[:33] + "..."

            ax_list.text(
                0.03,
                y_slots[idx],
                f"{idx + 1}.  [{time_tag}]  【{platform}】  {title}",
                fontsize=12,
                color="#1E293B",
                va="center",
            )
            if idx < len(top5_rows) - 1:
                line_y = y_slots[idx] - 0.08
                ax_list.plot([0.03, 0.97], [line_y, line_y], color="#F1F5F9", linewidth=1)

    fig2.text(
        0.95,
        0.025,
        f"統計區間：{today_date_str} 00:00 起 ｜ 異常/個資貼文：{len(priority_df)} 篇",
        ha="right",
        fontsize=10,
        color="#64748B",
    )

    plt.savefig(alert_img_path, bbox_inches="tight", facecolor=fig2.get_facecolor())
    plt.close(fig2)
    print(f"[儀表板] 已成功生成【{keyword}】雙圖卡：{dash_img_path} 與 {alert_img_path}")


def is_recent_article(pub_date_str, max_hours=MAX_ARTICLE_AGE_HOURS):
    if not pub_date_str or str(pub_date_str).strip() == "":
        return False

    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(hours=max_hours)

    dt_tw = parse_to_tw_datetime(pub_date_str)
    if dt_tw is not None:
        dt_utc = dt_tw.astimezone(timezone.utc)
        return cutoff_utc <= dt_utc <= (now_utc + timedelta(minutes=10))

    return False


def classify_article(title, content=""):
    clean_content = "" if content == "（請點擊連結查看完整貼文）" else str(content)
    text_to_check = f"{title} {clean_content}".lower()

    matched_categories = []
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(kw.lower() in text_to_check for kw in keywords):
            matched_categories.append(category)

    return " / ".join(matched_categories) if matched_categories else "一般諮詢/其他"


def matches_profile_rules(text_lower, must_contain_kws, topic_must_contain_kws, allow_lottery_words=False):
    if must_contain_kws and not any(kw.lower() in text_lower for kw in must_contain_kws):
        return False

    if topic_must_contain_kws and not any(kw.lower() in text_lower for kw in topic_must_contain_kws):
        return False

    noise_list = list(BASE_NOISE_KEYWORDS)
    if not allow_lottery_words:
        noise_list.append("抽獎")

    if any(noise in text_lower for noise in noise_list):
        return False

    return True


def strip_html_tags(raw_text):
    if not raw_text:
        return ""
    return BeautifulSoup(str(raw_text), "html.parser").get_text().strip()


def clean_threads_url(url):
    """移除 Threads 貼文 ID 後方冗長的中文 URL 編碼，同時相容 /post/ 與 /t/ 短網址"""
    m = re.match(r"(https?://(?:www\.)?threads\.(?:com|net)/(?:@[^/]+/post|t)/[A-Za-z0-9_-]+)", url)
    return m.group(1) if m else url


def is_valid_threads_post_url(url):
    """確認為 Threads 單一貼文網址（支援 /post/ 與 /t/ 兩種官方格式）"""
    u = str(url or "")
    return ("threads.net" in u or "threads.com" in u) and ("/post/" in u or "/t/" in u)


def is_media_threads_account(username):
    """判斷是否為新聞媒體或系統機器人 Threads 帳號"""
    u = str(username or "").lower().lstrip("@")
    return any(kw in u for kw in MEDIA_HANDLE_KEYWORDS)


def extract_apify_threads_fields(item):
    """相容 automation-lab~threads-scraper 及多款 Apify Threads 爬蟲欄位結構"""
    user_obj = item.get("user") if isinstance(item.get("user"), dict) else {}
    owner_obj = item.get("owner") if isinstance(item.get("owner"), dict) else {}
    post_obj = item.get("post") if isinstance(item.get("post"), dict) else item

    username = (
        item.get("username")
        or item.get("author_username")
        or item.get("authorUsername")
        or user_obj.get("username")
        or owner_obj.get("username")
        or post_obj.get("username")
        or item.get("author")
        or item.get("ownerUsername")
        or ""
    )
    username = str(username).strip().lstrip("@")

    caption_val = item.get("caption") or post_obj.get("caption")
    if isinstance(caption_val, dict):
        caption_text = caption_val.get("text", "")
    else:
        caption_text = caption_val or ""

    text = (
        item.get("text")
        or post_obj.get("text")
        or caption_text
        or item.get("content")
        or item.get("postText")
        or item.get("description")
        or ""
    )
    text = strip_html_tags(text).replace("\n", " ").strip()

    raw_url = (
        item.get("url")
        or item.get("postUrl")
        or item.get("post_url")
        or item.get("link")
        or item.get("permalink")
        or post_obj.get("url")
        or ""
    )
    code = item.get("code") or item.get("post_code") or post_obj.get("code") or item.get("shortCode") or ""
    if not raw_url and code:
        if username:
            raw_url = f"https://www.threads.com/@{username}/post/{code}"
        else:
            raw_url = f"https://www.threads.com/t/{code}"
    link = clean_threads_url(str(raw_url).strip())

    if not username and link:
        m_user = re.search(r"threads\.(?:com|net)/@([^/]+)/post/", link)
        if m_user:
            username = m_user.group(1)

    raw_time = (
        item.get("postedAt")
        or item.get("posted_at")
        or item.get("taken_at")
        or item.get("takenAt")
        or post_obj.get("taken_at")
        or item.get("publishedAt")
        or item.get("timestamp")
        or item.get("createdAt")
        or item.get("created_at")
        or item.get("date")
    )
    dt_parsed = parse_to_tw_datetime(raw_time)

    return username, text, link, dt_parsed


def fetch_apify_threads(queries, profile):
    """透過 Apify automation-lab~threads-scraper 抓取 48 小時內個人最新脆文"""
    token = APIFY_CONFIG["token"]
    actor_id = APIFY_CONFIG["actor_id"]
    max_items = APIFY_CONFIG["max_items_per_query"]

    if not token:
        msg = "尚未設定 APIFY_TOKEN，無法抓取 Threads 脆文。請至 GitHub Secrets 補填金鑰。"
        print(f"[Threads Apify] {msg}")
        return [], msg

    url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    params = {
        "token": token,
        "timeout": 110,
        "clean": "true",
    }

    now_tw = get_tw_now()
    posted_after_iso = (now_tw - timedelta(hours=48)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    results = []
    seen_links = set()
    quota_warning = ""

    payload = {
        "mode": "search",
        "searchQueries": queries,
        "searchSort": "recent",
        "maxPosts": max_items,
        "postedAfter": posted_after_iso,
    }

    try:
        res = requests.post(url, params=params, json=payload, timeout=120)
        body_lower = res.text.lower()

        if res.status_code in (401, 402, 403, 429) or any(
            kw in body_lower for kw in ("monthly usage", "usage limit", "not enough", "insufficient")
        ):
            quota_warning = (
                f"⚠️ Apify 本月 $5 免費額度已用完或 Token 失效（HTTP {res.status_code}）！\n"
                "系統不會扣款，免費額度將於下個週期自動重置；PTT 與新聞爬蟲仍正常運作。"
            )
            print(f"[Threads Apify 額度警戒] {res.status_code} | {res.text[:250]}")
            return [], quota_warning

        if res.status_code not in (200, 201):
            quota_warning = f"⚠️ Apify 呼叫失敗（HTTP {res.status_code}）：{res.text[:120]}"
            print(f"[Threads Apify 錯誤] 狀態碼：{res.status_code}，訊息：{res.text[:300]}")
            return [], quota_warning

        items = res.json()
        if not isinstance(items, list):
            print(f"[Threads Apify] 回傳格式非清單：{str(items)[:200]}")
            return [], ""

        print(f"[Threads Apify] 查詢 {queries}（48h 內）原始取得 {len(items)} 則貼文")
        if items and isinstance(items[0], dict):
            print(f"[Threads Apify] 範例欄位名稱：{list(items[0].keys())[:12]}")

        for item in items:
            if not isinstance(item, dict):
                continue

            username, text, link, dt_parsed = extract_apify_threads_fields(item)
            if not link or link in seen_links:
                continue
            if not is_valid_threads_post_url(link):
                print(f"[Threads 略過非貼文網址] {link}")
                continue

            if profile.get("exclude_media_accounts") and is_media_threads_account(username):
                print(f"[Threads 略過媒體/機器人帳號] @{username}")
                continue

            if dt_parsed is not None:
                age_hours = (now_tw - dt_parsed).total_seconds() / 3600
                if age_hours > 48:
                    print(f"[Threads 舊文略過] {dt_parsed.strftime('%Y-%m-%d %H:%M')} | @{username}")
                    continue

            combined_lower = f"{username} {text} {link}".lower()
            if not matches_profile_rules(
                combined_lower,
                profile["must_contain"],
                profile.get("topic_must_contain", []),
                profile.get("allow_lottery_words", False),
            ):
                continue

            seen_links.add(link)
            author_label = f"@{username}" if username else "Threads網友"
            display_title = f"{author_label}：{text}" if text else author_label
            category = classify_article(display_title, text)

            now_str = now_tw.strftime("%Y-%m-%d %H:%M:%S")
            pub_str = dt_parsed.strftime("%Y-%m-%d %H:%M:%S") if dt_parsed else now_str

            results.append({
                "抓取時間": now_str,
                "主題分類": category,
                "平台分類": "Threads (脆)",
                "來源網站": f"Threads {author_label}",
                "文章標題": display_title[:120],
                "發布時間": pub_str,
                "文章連結": link,
                "內文摘要": text[:800] if text else "（請點擊連結查看完整脆文）",
            })
    except Exception as e:
        quota_warning = f"⚠️ Apify 連線逾時或發生例外：{str(e)[:120]}"
        print(f"[Threads Apify] 發生例外錯誤: {e}")

    print(f"[Threads Apify] 最終通過過濾 {len(results)} 則個人脆文。")
    return results, quota_warning


def fetch_google_rss(query, platform_label, profile, max_results=20):
    time_bounded_query = f"{query} when:1d"
    encoded_q = urllib.parse.quote(time_bounded_query)
    url = f"https://news.google.com/rss/search?q={encoded_q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant&tbs=qdr:d"

    results = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(res.content, "xml")
        items = soup.find_all("item")

        for item in items[:max_results]:
            title = item.title.text.strip() if item.title else ""
            title_lower = title.lower()

            if not matches_profile_rules(
                title_lower,
                profile["must_contain"],
                profile.get("topic_must_contain", []),
                profile.get("allow_lottery_words", False),
            ):
                continue

            link = ""
            if item.link and item.link.text and item.link.text.strip():
                link = item.link.text.strip()
            elif item.link and item.link.next_sibling:
                link = str(item.link.next_sibling).strip()

            pub_date = item.pubDate.text.strip() if item.pubDate else ""
            source = item.source.text.strip() if item.source else platform_label

            if not is_recent_article(pub_date):
                continue

            summary = "（請點擊連結查看完整貼文）"
            category = classify_article(title, summary)

            results.append({
                "抓取時間": get_tw_now().strftime("%Y-%m-%d %H:%M:%S"),
                "主題分類": category,
                "平台分類": platform_label,
                "來源網站": source,
                "文章標題": title,
                "發布時間": pub_date,
                "文章連結": link,
                "內文摘要": summary,
            })
    except Exception as e:
        print(f"[{platform_label}] 抓取發生錯誤: {e}")

    return results


def fetch_ptt_board(board_name, platform_label, keyword="", pages=2, strict_filter=False, profile=None):
    base_url = "https://www.ptt.cc"
    if keyword:
        encoded_kw = urllib.parse.quote(keyword)
        current_url = f"{base_url}/bbs/{board_name}/search?q={encoded_kw}"
    else:
        current_url = f"{base_url}/bbs/{board_name}/index.html"

    cookies = {"over18": "1"}
    results = []

    for _ in range(pages):
        try:
            res = requests.get(current_url, headers=HEADERS, cookies=cookies, timeout=10)
            if res.status_code != 200:
                break

            soup = BeautifulSoup(res.text, "html.parser")
            entries = soup.find_all("div", class_="r-ent")
            stop_paging = False

            for entry in reversed(entries):
                title_div = entry.find("div", class_="title")
                a_tag = title_div.find("a") if title_div else None
                if not a_tag:
                    continue

                title = a_tag.text.strip()
                if title.startswith("[公告]"):
                    continue

                link = base_url + a_tag["href"]

                art_res = requests.get(link, headers=HEADERS, cookies=cookies, timeout=10)
                art_soup = BeautifulSoup(art_res.text, "html.parser")
                main_content = art_soup.find("div", id="main-content")

                pub_time, combined_text = "", ""
                if main_content:
                    metas = main_content.find_all("span", class_="article-meta-value")
                    pub_time = metas[3].text.strip() if len(metas) >= 4 else ""

                    if not pub_time or not is_recent_article(pub_time):
                        stop_paging = True
                        continue

                    push_texts = []
                    push_ips = []

                    author_ip_match = re.search(r"來自:\s*((?:\d{1,3}\.){3}\d{1,3})", main_content.text)
                    if author_ip_match:
                        push_ips.append(author_ip_match.group(1))

                    for push_div in main_content.find_all("div", class_="push")[-50:]:
                        p_content = push_div.find("span", class_="push-content")
                        if p_content:
                            push_texts.append(p_content.text.lstrip(": ").strip())

                        p_ipdt = push_div.find("span", class_="push-ipdatetime")
                        if p_ipdt:
                            ip_found = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", p_ipdt.text)
                            if ip_found:
                                push_ips.append(ip_found.group(0))

                    resolved_regions = resolve_ips_to_regions(push_ips)
                    ip_summary = ""
                    if resolved_regions:
                        reg_counts = Counter(resolved_regions)
                        ip_summary = "、".join([f"{k}:{v}" for k, v in reg_counts.most_common(4)])

                    for tag in main_content.find_all(
                        "div", class_=["article-metaline", "article-metaline-right", "push"]
                    ):
                        tag.decompose()

                    raw_text = main_content.text.strip()
                    body_text = (
                        raw_text.split("※ 發信站:")[0].strip()
                        if "※ 發信站:" in raw_text
                        else raw_text
                    )
                    pushes_joined = " | ".join(push_texts)
                    combined_text = body_text
                    if ip_summary:
                        combined_text += f"\n【IP定位】{ip_summary}"
                    if pushes_joined:
                        combined_text += f"\n【推文回報】{pushes_joined}"

                if strict_filter and profile:
                    check_lower = f"{title} {combined_text}".lower()
                    if not matches_profile_rules(
                        check_lower,
                        profile["must_contain"],
                        profile.get("topic_must_contain", []),
                        profile.get("allow_lottery_words", False),
                    ):
                        continue

                category = classify_article(title, combined_text)

                results.append({
                    "抓取時間": get_tw_now().strftime("%Y-%m-%d %H:%M:%S"),
                    "主題分類": category,
                    "平台分類": platform_label,
                    "來源網站": f"PTT {board_name}",
                    "文章標題": title,
                    "發布時間": pub_time,
                    "文章連結": link,
                    "內文摘要": combined_text[:900],
                })
                time.sleep(0.4)

            if stop_paging:
                break

            paging_div = soup.find("div", class_="btn-group-paging")
            prev_btn = paging_div.find_all("a", class_="btn")[1] if paging_div else None
            if prev_btn and "href" in prev_btn.attrs:
                current_url = base_url + prev_btn["href"]
            else:
                break
        except Exception as e:
            print(f"[PTT {board_name}] 抓取發生錯誤: {e}")
            break

    return results


def run_single_profile_crawl(profile):
    keyword = profile["name"]
    output_file = profile["csv_file"]
    dash_img_path = os.path.join(BASE_DIR, profile["dash_img"])
    alert_img_path = os.path.join(BASE_DIR, profile["alert_img"])
    state_file = profile["state_file"]

    new_data = []
    api_quota_warning = ""
    print(f"\n=== 開始執行【{keyword}】獨立爬蟲專案 ===")

    for board_name, label, kw, pages, strict in profile["ptt_targets"]:
        new_data.extend(
            fetch_ptt_board(
                board_name, label, keyword=kw, pages=pages,
                strict_filter=strict, profile=profile
            )
        )

    if profile.get("news_query"):
        new_data.extend(fetch_google_rss(profile["news_query"], "新聞媒體", profile, max_results=20))

    for platform_name, search_query in profile["rss_social_targets"]:
        new_data.extend(fetch_google_rss(search_query, platform_name, profile, max_results=20))
        time.sleep(0.8)

    if profile.get("apify_threads_queries"):
        apify_rows, api_quota_warning = fetch_apify_threads(
            profile["apify_threads_queries"], profile
        )
        new_data.extend(apify_rows)

    column_order = [
        "抓取時間", "主題分類", "平台分類", "來源網站",
        "文章標題", "發布時間", "文章連結", "內文摘要",
    ]

    df_new = pd.DataFrame(new_data, columns=column_order)
    if not df_new.empty:
        df_new.drop_duplicates(subset=["文章連結"], inplace=True)
        df_new.drop_duplicates(subset=["文章標題"], inplace=True)

    today_prefix = get_tw_now().strftime("%Y-%m-%d")
    use_old_data = False

    if os.path.exists(output_file):
        try:
            df_old = pd.read_csv(output_file, encoding="utf-8-sig")
            if not df_old.empty and "抓取時間" in df_old.columns:
                valid_cats = "區域/骨幹斷網|個資/資安/抽獎簡訊|帳務/簡訊/App異常|轉播/活動塞車|資費/續約/攜碼潮|一般諮詢/其他"
                df_old_today = df_old[
                    df_old["抓取時間"].astype(str).str.startswith(today_prefix)
                    & df_old["主題分類"].astype(str).str.contains(valid_cats, na=False)
                ]
                if profile["id"] == "threads" and not df_old_today.empty:
                    df_old_today = df_old_today[
                        df_old_today["文章連結"].astype(str).str.contains("/post/|/t/", na=False)
                    ]
                    if profile.get("exclude_media_accounts"):
                        media_pat = "|".join(re.escape(k) for k in MEDIA_HANDLE_KEYWORDS)
                        df_old_today = df_old_today[
                            ~df_old_today["文章連結"].astype(str).str.lower().str.contains(media_pat, na=False)
                        ]
                if not df_old_today.empty:
                    use_old_data = True
                    df_old = df_old_today
                else:
                    print(f"[{keyword} 自動重置] 已自動清空過期或媒體殘留資料！")
        except Exception as e:
            print(f"[{keyword} 每日重置] 讀取舊檔異常：{e}")

    if use_old_data:
        old_links = set(df_old["文章連結"].dropna().astype(str))
        old_titles = set(df_old["文章標題"].dropna().astype(str))

        mask_new = (~df_new["文章連結"].astype(str).isin(old_links)) & (
            ~df_new["文章標題"].astype(str).isin(old_titles)
        )
        df_filtered = df_new[mask_new]
        df_final = pd.concat([df_filtered, df_old], ignore_index=True)
    else:
        df_filtered = df_new
        df_final = df_new

    df_final = df_final[column_order]
    df_final.to_csv(output_file, index=False, encoding="utf-8-sig")

    platform_breakdown = df_final["平台分類"].value_counts().to_dict() if not df_final.empty else {}
    print(f"[{keyword} 統計] 本次新抓：{len(df_filtered)} 篇｜今日累積：{len(df_final)} 篇｜平台分佈：{platform_breakdown}")

    alert_articles = (
        df_filtered[df_filtered["主題分類"].str.contains(
            "區域/骨幹斷網|個資/資安/抽獎簡訊|帳務/簡訊/App異常|轉播/活動塞車", na=False
        )]
        if not df_filtered.empty
        else pd.DataFrame(columns=column_order)
    )

    now_dt = get_tw_now()
    cutoff_1h = now_dt - timedelta(hours=1)
    last_1h_rows = []
    for _, row in df_final.iterrows():
        dt = parse_to_tw_datetime(row.get("發布時間")) or parse_to_tw_datetime(row.get("抓取時間"))
        if dt and cutoff_1h <= dt <= (now_dt + timedelta(minutes=10)):
            last_1h_rows.append(row)
    df_1h = pd.DataFrame(last_1h_rows) if last_1h_rows else pd.DataFrame(columns=column_order)

    generate_dashboards(
        df_final,
        new_count=len(df_filtered),
        alert_count=len(alert_articles),
        last_1h_count=len(df_1h),
        keyword=keyword,
        dash_img_path=dash_img_path,
        alert_img_path=alert_img_path,
    )

    region_str, service_str = extract_hotspots(df_final)

    if profile.get("show_all_in_line"):
        latest_for_line = df_1h.head(5) if not df_1h.empty else df_final.head(5)
    else:
        df_relevant = (
            df_final[df_final["主題分類"] != "一般諮詢/其他"]
            if not df_final.empty
            else pd.DataFrame(columns=column_order)
        )
        df_1h_relevant = (
            df_1h[df_1h["主題分類"] != "一般諮詢/其他"]
            if not df_1h.empty
            else pd.DataFrame(columns=column_order)
        )
        latest_for_line = df_1h_relevant.head(5) if not df_1h_relevant.empty else df_relevant.head(5)
        if latest_for_line.empty and not df_final.empty:
            latest_for_line = df_final.head(5)

    state = {
        "keyword": keyword,
        "dash_img": profile["dash_img"],
        "alert_img": profile["alert_img"],
        "new_count": len(df_filtered),
        "total_count": len(df_final),
        "last_1h_count": len(df_1h),
        "region_hotspot": region_str,
        "service_hotspot": service_str,
        "alerts": alert_articles.head(8).to_dict(orient="records"),
        "latest_links": latest_for_line.to_dict(orient="records"),
        "api_quota_warning": api_quota_warning,
    }
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)


def step_crawl_and_plot():
    for profile in PROFILES:
        run_single_profile_crawl(profile)


def send_line_push_for_profile(profile):
    state_file = profile["state_file"]
    if not os.path.exists(state_file):
        return

    token = LINE_CONFIG["channel_access_token"]
    user_id = LINE_CONFIG["user_id"]
    if not token or not user_id:
        print("[LINE 錯誤] LINE_TOKEN 或 LINE_USER_ID 為空值！")
        return

    with open(state_file, "r", encoding="utf-8") as f:
        state = json.load(f)

    alerts = state.get("alerts", [])
    latest_links = state.get("latest_links", [])
    new_count = state.get("new_count", 0)
    total_count = state.get("total_count", 0)
    last_1h_count = state.get("last_1h_count", 0)
    keyword = state.get("keyword", profile["name"])
    region_str = state.get("region_hotspot", "")
    service_str = state.get("service_hotspot", "")
    quota_warning = state.get("api_quota_warning", "")

    is_manual = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    if (
        not alerts
        and not quota_warning
        and not is_manual
        and not (ALWAYS_SEND_DASHBOARD_ON_NEW and new_count > 0)
    ):
        print(f"[LINE 略過] 【{keyword}】本次無新異常且無需發送戰情圖。")
        return

    now_str = get_tw_now().strftime("%Y-%m-%d %H:%M")
    repo = os.environ.get("GITHUB_REPO", "")
    branch = os.environ.get("GITHUB_BRANCH", "main")
    cache_buster = int(time.time())

    img1_url = f"https://raw.githubusercontent.com/{repo}/{branch}/{state['dash_img']}?t={cache_buster}" if repo else ""
    img2_url = f"https://raw.githubusercontent.com/{repo}/{branch}/{state['alert_img']}?t={cache_buster}" if repo else ""

    if alerts:
        lines = [
            f"🚨 【{keyword} 客服進線爆量速報】",
            f"偵測到 {len(alerts)} 篇「{keyword}」最新動態！",
            f"⚡ 近 1 小時新動態：{last_1h_count} 篇",
            f"📍 地區熱點（含發文/推文IP）：{region_str}",
            f"📡 影響業務（含推文）：{service_str}",
            f"🕒 查詢時間：{now_str}",
            "━━━━━━━━━━━━━━",
        ]
        for idx, row in enumerate(alerts, start=1):
            dt = parse_to_tw_datetime(row.get("發布時間")) or parse_to_tw_datetime(row.get("抓取時間"))
            time_tag = dt.strftime("%H:%M") if dt else "--:--"
            lines.append(f"\n{idx}. [{time_tag}] [{row['平台分類']}] {row['文章標題']}")
            if row.get("文章連結"):
                lines.append(f"🔗 {row['文章連結']}")
    else:
        lines = [
            f"📊 【{keyword} 客服輿情即時快報】",
            f"⚡ 近 1 小時新動態：{last_1h_count} 篇｜今日累積：{total_count} 篇",
            f"📍 地區熱點（含發文/推文IP）：{region_str}",
            f"📡 業務熱點：{service_str}",
            f"🕒 查詢時間：{now_str}（目前無新增異常告警）",
        ]
        if latest_links:
            section_title = "⚡ 近 1 小時重點動態：" if last_1h_count > 0 else "📋 今日重點動態（Top 5）："
            lines.append(f"━━━━━━━━━━━━━━\n{section_title}")
            for idx, row in enumerate(latest_links[:5], start=1):
                dt = parse_to_tw_datetime(row.get("發布時間")) or parse_to_tw_datetime(row.get("抓取時間"))
                time_tag = dt.strftime("%H:%M") if dt else "--:--"
                lines.append(f"\n{idx}. [{time_tag}] [{row['主題分類']}] [{row['平台分類']}] {row['文章標題']}")
                if row.get("文章連結"):
                    lines.append(f"🔗 {row['文章連結']}")
        else:
            lines.append(f"━━━━━━━━━━━━━━\n✅ 今日目前無任何【{keyword}】相關貼文。")

    if quota_warning:
        lines.insert(0, f"{quota_warning}\n━━━━━━━━━━━━━━")

    messages = [{"type": "text", "text": "\n".join(lines)}]

    if img1_url:
        messages.append({
            "type": "image",
            "originalContentUrl": img1_url,
            "previewImageUrl": img1_url,
        })
    if img2_url:
        messages.append({
            "type": "image",
            "originalContentUrl": img2_url,
            "previewImageUrl": img2_url,
        })

    url = "https://api.line.me/v2/bot/message/push"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }
    payload = {
        "to": user_id,
        "messages": messages,
    }

    res = requests.post(url, headers=headers, json=payload, timeout=15)
    if res.status_code == 200:
        print(f"[LINE 通知] 已成功發送【{keyword}】雙圖卡與連結！")
    else:
        print(f"[LINE 失敗] 【{keyword}】狀態碼：{res.status_code}，錯誤：{res.text}")


def step_notify():
    if not LINE_CONFIG["enabled"]:
        return
    for profile in PROFILES:
        send_line_push_for_profile(profile)
        time.sleep(1)


if __name__ == "__main__":
    if "--step" in sys.argv:
        step_name = sys.argv[sys.argv.index("--step") + 1]
        if step_name == "crawl_and_plot":
            step_crawl_and_plot()
        elif step_name == "notify":
            step_notify()
    else:
        step_crawl_and_plot()
