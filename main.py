import streamlit as st
import requests
import pandas as pd
import plotly.graph_objects as go
import datetime
from openai import OpenAI
import streamlit_folium as st_folium
import folium
import time
import os

# --- 1. 初始化與 CSV 讀取設定 ---
st.set_page_config(page_title="HK Weather Monitoring Pro Max", layout="wide")
LOG_FILE = "weather_log.csv"

# 🔄 側邊欄：刷新按鈕
if st.sidebar.button("🔄 刷新即時數據"):
    st.cache_data.clear()
    st.rerun()

# 初始化數據歷史紀錄 (嘗試從 CSV 讀取)
if 'history_df' not in st.session_state:
    if os.path.exists(LOG_FILE):
        st.session_state.history_df = pd.read_csv(LOG_FILE)
    else:
        st.session_state.history_df = pd.DataFrame(columns=['Time', 'Temperature', 'Humidity', 'Rainfall'])

if 'rain_history' not in st.session_state:
    st.session_state.rain_history = []
if 'last_trend_update' not in st.session_state:
    st.session_state.last_trend_update = 0

STATION_COORDS = {
    "京士柏": [22.3119, 114.1728], "香港天文台": [22.3022, 114.1747],
    "黃竹坑": [22.2478, 114.1736], "打鼓嶺": [22.5286, 114.1567],
    "流浮山": [22.4689, 113.9836], "大埔": [22.4461, 114.1789],
    "沙田": [22.4014, 114.2106], "屯門": [22.3858, 113.9642],
    "啟德": [22.3153, 114.2133], "山頂": [22.2778, 114.1447],
    "赤鱲角": [22.3094, 113.9219], "長洲": [22.2011, 114.1267]
}

client = OpenAI(base_url="http://localhost:1234/v1", api_key="lm-studio")

# --- 2. 數據抓取函數 ---
@st.cache_data(ttl=60)
def fetch_hko(data_type):
    url = f"https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType={data_type}&lang=tc"
    try: return requests.get(url).json()
    except: return {}

@st.cache_data(ttl=60)
def fetch_rainfall():
    url = "https://data.weather.gov.hk/weatherAPI/opendata/hourlyRainfall.php?lang=tc"
    try: return requests.get(url).json()
    except: return {}

def get_latest_radar_url():
    now = datetime.datetime.now() - datetime.timedelta(minutes=12)
    minute = (now.minute // 12) * 12
    timestamp = now.strftime(f"%Y%m%d%H{minute:02d}")
    return f"https://www.hko.gov.hk/wxinfo/radars/rad_128_png/2d128nradar_{timestamp}.jpg"

# --- 3. 核心邏輯與數據紀錄 (含 CSV 寫入) ---
def process_weather_data(curr_data, rain_data, fnd_data, swt_data):
    rain_list = [float(r['value']) for r in rain_data.get('hourlyRainfall', []) if r['value'] != 'M']
    max_rain = max(rain_list) if rain_list else 0
    
    # 紀錄到歷史紀錄並存入 CSV
    try:
        t_now = float(curr_data['temperature']['data'][0]['value'])
        h_now = float(curr_data['humidity']['data'][0]['value'])
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        
        # 檢查是否已紀錄過該分鐘
        if st.session_state.history_df.empty or st.session_state.history_df['Time'].iloc[-1] != now_str:
            new_row = pd.DataFrame({
                'Time': [now_str],
                'Temperature': [t_now],
                'Humidity': [h_now],
                'Rainfall': [max_rain]
            })
            # 更新 session 和 CSV
            st.session_state.history_df = pd.concat([st.session_state.history_df, new_row], ignore_index=True)
            st.session_state.history_df.to_csv(LOG_FILE, index=False) # 存入 CSV
    except: pass

    # 趨勢計算 (雨量)
    curr_time = time.time()
    if curr_time - st.session_state.last_trend_update > 60:
        st.session_state.rain_history.append(max_rain)
        if len(st.session_state.rain_history) > 6: st.session_state.rain_history.pop(0)
        st.session_state.last_trend_update = curr_time

    trend_icon = "↑" if (len(st.session_state.rain_history) >= 2 and st.session_state.rain_history[-1] > st.session_state.rain_history[-2]) else "─"

    psr = fnd_data.get('weatherForecast', [{}])[0].get('PSR', 'Low')
    psr_base = {"High": 40, "Medium High": 25, "Medium": 10}.get(psr, 0)

    probs = {
        "雷暴 (WTS)": 95 if curr_data.get('lightning', {}).get('data', [{}])[0].get('occur') == 'true' else 0,
        "黃雨 (WRAINA)": min(99, psr_base + (max_rain/30)*70),
        "紅雨 (WRAINR)": min(99, (max_rain/50)*85) if max_rain > 20 else 0,
        "黑雨 (WRAINB)": min(99, (max_rain/70)*95) if max_rain > 40 else 0,
        "八號烈風 (TC8)": 85 if "八號" in str(swt_data) else 0,
        "酷熱 (WHOT)": 80 if float(curr_data.get('temperature', {}).get('data', [{'value': 25}])[0]['value']) >= 33 else 0,
        "寒冷 (WCOLD)": 80 if float(curr_data.get('temperature', {}).get('data', [{'value': 25}])[0]['value']) <= 12 else 0,
        "新界北水浸": 80 if max_rain > 60 else 0
    }
    return probs, trend_icon, max_rain

# --- 4. 數據加載 ---
curr = fetch_hko('rhrread')
rain_data = fetch_rainfall()
fnd = fetch_hko('fnd')
swt = fetch_hko('swt')
warn_data = fetch_hko('warnsum')
all_probs, trend_icon, current_max_rain = process_weather_data(curr, rain_data, fnd, swt)

# --- 5. UI 介面 ---
st.title("⛈️ 香港氣象監控中心 Pro Max (CSV Archive)")

# 側邊欄
st.sidebar.divider()
st.sidebar.subheader("🚨 現時天氣警告")
if warn_data:
    for key, val in warn_data.items():
        if isinstance(val, dict) and 'name' in val: st.sidebar.error(f"【{val['name']}】\n{val['actionCode']}")
else: st.sidebar.success("當前無生效天氣警告 (´▽｀)")

st.sidebar.divider()
st.sidebar.image(get_latest_radar_url(), use_container_width=True, caption="📡 即時雷達動態")

tab_dash, tab_map, tab_warningPredict, tab_ai = st.tabs(["📊 數據看板", "📍 互動地圖", "🔮 預警機率", "🤖 AI 主任"])

with tab_dash:
    c1, c2, c3 = st.columns(3)
    t_now = curr.get('temperature', {}).get('data', [{'value': '--'}])[0]['value']
    h_now = curr.get('humidity', {}).get('data', [{'value': '--'}])[0]['value']
    c1.metric("當前溫度", f"{t_now}°C")
    c2.metric("相對濕度", f"{h_now}%")
    c3.metric("最大雨量", f"{current_max_rain} mm/h", f"趨勢: {trend_icon}")

    # 📈 歷史數據趨勢圖 (從 CSV/Session 讀取)
    st.divider()
    st.subheader("📈 今日數據趨勢 (已連結 CSV 存檔)")
    if not st.session_state.history_df.empty:
        # 只顯示最近 24 小時的數據
        plot_df = st.session_state.history_df.tail(144) 
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=plot_df['Time'], y=plot_df['Temperature'], name="溫度 (°C)", line=dict(color='red', width=3)))
        fig.add_trace(go.Scatter(x=plot_df['Time'], y=plot_df['Humidity'], name="濕度 (%)", line=dict(color='blue', width=2, dash='dot'), yaxis="y2"))
        fig.update_layout(title="歷史氣溫與濕度演變", xaxis_title="時間", yaxis_title="溫度 (°C)", yaxis2=dict(title="濕度 (%)", overlaying="y", side="right"), hovermode="x unified")
        st.plotly_chart(fig, use_container_width=True)
        st.caption(f"目前已儲存紀錄數：{len(st.session_state.history_df)} 筆")
    else:
        st.info("正在累積數據並寫入 CSV... (´･ω･`)")

    # 九天預報網格
    st.divider()
    st.subheader("🗓️ 九天天氣預報")
    with st.expander("▲ 天氣概況", expanded=True):
        st.info(fnd.get('generalSituation', '暫無數據'))
    
    f_list = fnd.get('weatherForecast', [])
    if f_list:
        cols = st.columns(9)
        for i, day in enumerate(f_list):
            with cols[i]:
                d = day['forecastDate']
                st.markdown(f"**{d[4:6]}/{d[6:8]}**\n\n週{day['week'][2:]}")
                icon = "☀️" if "天晴" in day['forecastWeather'] else "⛅" if "多雲" in day['forecastWeather'] else "🌧️"
                st.markdown(f"### {icon}\n**{day['forecastMintemp']['value']}-{day['forecastMaxtemp']['value']}°C**")
                psr = day.get('PSR', 'Low')
                p_c = "red" if psr == "High" else "orange" if "Medium" in psr else "#4CAF50"
                st.markdown(f"<span style='color:{p_c}; font-size:0.8em; font-weight:bold;'>PSR: {psr}</span>", unsafe_allow_html=True)

with tab_map:
    mode = st.radio("切換圖層：", ["氣溫", "雨量"], horizontal=True)
    m = folium.Map(location=[22.35, 114.15], zoom_start=11, tiles="CartoDB positron")
    if mode == "氣溫":
        for item in curr.get('temperature', {}).get('data', []):
            if item['place'] in STATION_COORDS:
                lat, lon = STATION_COORDS[item['place']]
                v = item['value']
                folium.CircleMarker([lat, lon], radius=10, color="orange", fill=True, tooltip=f"{item['place']}:{v}°C").add_to(m)
                folium.map.Marker([lat, lon], icon=folium.DivIcon(html=f'<div style="font-size:10pt; color:orange; font-weight:bold;">{v}</div>')).add_to(m)
    else:
        for r in rain_data.get('hourlyRainfall', []):
            if r['automaticWeatherStation'] in STATION_COORDS and r['value'] != 'M':
                lat, lon = STATION_COORDS[r['automaticWeatherStation']]
                v = float(r['value'])
                c = "purple" if v >= 30 else "darkblue" if v > 0 else "lightblue"
                folium.CircleMarker([lat, lon], radius=5+(v*0.5), color=c, fill=True, tooltip=f"{r['automaticWeatherStation']}:{v}mm").add_to(m)
    st_folium.st_folium(m, width=1200, height=500)

with tab_warningPredict:
    st.header(f"🔮 預警機率")
    p_cols = st.columns(4)
    p_keys = list(all_probs.keys())
    for i in range(len(p_keys)):
        k = p_keys[i]
        p_cols[i % 4].metric(k, f"{int(all_probs[k])}%")
        p_cols[i % 4].progress(all_probs[k] / 100)

with tab_ai:
    if st.button("🤖 啟動專家分析"):
        prompt = f"分析：目前雨量 {current_max_rain}mm/h，PSR 為 {fnd.get('weatherForecast',[{}])[0].get('PSR', 'Low')}。按 30/50/70mm 準則分析風險。"
        try:
            res = client.chat.completions.create(model="local-model", messages=[{"role": "user", "content": prompt}])
            st.info(res.choices[0].message.content)
        except: st.warning("LM Studio 未啟動")

st.caption(f"數據來源：香港天文台 | 歷史存檔路徑：{LOG_FILE}")