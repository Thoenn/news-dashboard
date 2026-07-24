import os
import json
import requests
import hashlib
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from flask import Flask, request, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

NEWS_API_KEY = os.environ.get('NEWS_API_KEY', '')
DEEPSEEK_API_KEY = os.environ.get('DEEPSEEK_API_KEY', '')
DEEPSEEK_API_URL = os.environ.get('DEEPSEEK_API_URL', 'https://api.deepseek.com')
REDDIT_CLIENT_ID = os.environ.get('REDDIT_CLIENT_ID', '')
REDDIT_CLIENT_SECRET = os.environ.get('REDDIT_CLIENT_SECRET', '')

DB_PATH = '/app/data/news.db'
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

lock = threading.Lock()

def init_db():
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS articles (
            id TEXT PRIMARY KEY,
            source TEXT,
            title TEXT,
            url TEXT,
            score INTEGER DEFAULT 0,
            data TEXT,
            fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS metrics_cache (
            key TEXT PRIMARY KEY,
            data TEXT,
            fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS seen_ids (
            id TEXT PRIMARY KEY,
            source TEXT,
            seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS newsapi_usage (
            date TEXT PRIMARY KEY,
            count INTEGER DEFAULT 0
        )''')
        conn.commit()
        conn.close()

init_db()

def db_get_article(article_id):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('SELECT data FROM articles WHERE id = ?', (article_id,))
        row = c.fetchone()
        conn.close()
        return json.loads(row[0]) if row else None

def db_save_article(article_id, source, title, url, score, data_dict):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''INSERT OR REPLACE INTO articles (id, source, title, url, score, data, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)''',
            (article_id, source, title, url, score, json.dumps(data_dict)))
        conn.commit()
        conn.close()

def db_get_recent_articles(source, limit=10, min_score=0):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''SELECT data FROM articles
            WHERE source = ? AND score >= ?
            ORDER BY score DESC, fetched_at DESC
            LIMIT ?''', (source, min_score, limit))
        rows = c.fetchall()
        conn.close()
        return [json.loads(r[0]) for r in rows] if rows else []

def db_is_seen(article_id):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('SELECT 1 FROM seen_ids WHERE id = ?', (article_id,))
        row = c.fetchone()
        conn.close()
        return row is not None

def db_mark_seen(article_id, source):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''INSERT OR IGNORE INTO seen_ids (id, source, seen_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)''', (article_id, source))
        c.execute('DELETE FROM seen_ids WHERE seen_at < datetime("now", "-7 days")')
        conn.commit()
        conn.close()

def db_get_newsapi_usage(today):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('SELECT count FROM newsapi_usage WHERE date = ?', (today,))
        row = c.fetchone()
        conn.close()
        return row[0] if row else 0

def db_set_newsapi_usage(today, count):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''INSERT OR REPLACE INTO newsapi_usage (date, count)
            VALUES (?, ?)''', (today, count))
        conn.commit()
        conn.close()

def db_get_metrics(key, max_age=3600):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''SELECT data FROM metrics_cache
            WHERE key = ? AND fetched_at > datetime("now", ?)''',
            (key, f'-{max_age} seconds'))
        row = c.fetchone()
        conn.close()
        return json.loads(row[0]) if row else None

def db_set_metrics(key, data):
    with lock:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''INSERT OR REPLACE INTO metrics_cache (key, data, fetched_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)''', (key, json.dumps(data)))
        conn.commit()
        conn.close()

cache = {}
CACHE_DURATION = 600

def get_cached(key, ttl=CACHE_DURATION):
    if key in cache:
        entry = cache[key]
        if (datetime.now() - entry['time']).seconds < ttl:
            return entry['data']
    return None

def set_cache(key, data):
    cache[key] = {'data': data, 'time': datetime.now()}

NEWS_CATEGORIES = ['general', 'world', 'technology', 'science', 'business', 'health', 'entertainment', 'sports']

today_str = lambda: datetime.now().strftime('%Y-%m-%d')

def check_newsapi_quota():
    usage = db_get_newsapi_usage(today_str())
    return usage < 90

def inc_newsapi_usage():
    usage = db_get_newsapi_usage(today_str()) + 1
    db_set_newsapi_usage(today_str(), usage)

def article_id(url, title):
    return hashlib.md5(f"{url}{title}".encode()).hexdigest()[:16]

def fetch_news(category='general', page=1, page_size=4):
    fallback_key = f'newsapi_{category}'
    cache_key = f'news_{category}_{page}_{page_size}'

    db_articles = db_get_recent_articles(fallback_key, page_size)
    if len(db_articles) >= page_size:
        return db_articles

    cached = get_cached(cache_key)
    if cached:
        return cached

    if check_newsapi_quota():
        articles = []
        try:
            if category == 'world':
                r = requests.get('https://newsapi.org/v2/everything', params={
                    'q': 'world news', 'page': page, 'pageSize': page_size,
                    'language': 'en', 'sortBy': 'publishedAt', 'apiKey': NEWS_API_KEY
                }, timeout=10)
            else:
                r = requests.get('https://newsapi.org/v2/top-headlines', params={
                    'category': category, 'page': page, 'pageSize': page_size,
                    'language': 'en', 'apiKey': NEWS_API_KEY
                }, timeout=10)
            inc_newsapi_usage()
            data = r.json()
            if data.get('status') == 'ok':
                for a in data.get('articles', []):
                    art = {
                        'title': a.get('title', ''),
                        'description': a.get('description', ''),
                        'url': a.get('url', ''),
                        'urlToImage': a.get('urlToImage', ''),
                        'source': a.get('source', {}).get('name', '') or a.get('source', ''),
                        'author': a.get('author', ''),
                        'publishedAt': a.get('publishedAt', ''),
                    }
                    articles.append(art)
                    aid = article_id(art['url'], art['title'])
                    db_save_article(aid, fallback_key, art['title'], art['url'], 0, art)
        except:
            pass
        if articles:
            set_cache(cache_key, articles)
            return articles

    persisted = db_get_recent_articles(fallback_key, page_size)
    if persisted:
        return persisted
    return []

def get_reddit_token():
    if not REDDIT_CLIENT_ID:
        return None
    try:
        auth = requests.auth.HTTPBasicAuth(REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET)
        r = requests.post('https://www.reddit.com/api/v1/access_token',
            auth=auth, data={'grant_type': 'client_credentials'},
            headers={'User-Agent': 'NewsDashboard/1.0'}, timeout=10)
        return r.json().get('access_token')
    except:
        return None

def fetch_reddit_top(subreddit='news', page_size=10):
    cache_key = f'reddit_{subreddit}_{page_size}'
    cached = get_cached(cache_key)
    if cached:
        return cached

    try:
        token = get_reddit_token()
        headers = {'User-Agent': 'Mozilla/5.0 (compatible; NewsDashboard/1.0)'}
        if token:
            headers['Authorization'] = f'Bearer {token}'
            url = f'https://oauth.reddit.com/r/{subreddit}/hot.json?limit={page_size}'
        else:
            url = f'https://www.reddit.com/r/{subreddit}/hot.json?limit={page_size}'
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code != 200 and not token:
            url = f'https://www.reddit.com/r/{subreddit}/hot.json?limit={page_size}'
            r = requests.get(url, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'}, timeout=10)
        if r.status_code != 200:
            print(f'Reddit {subreddit} returned {r.status_code}', flush=True)
            fallback = db_get_recent_articles(f'reddit_{subreddit}', page_size)
            if not fallback:
                hn = fetch_hn_top(8)
                for a in hn:
                    a['source'] = a['source'] + f' (r/{subreddit})'
                fallback = hn
            return fallback

        data = r.json()
        articles = []
        for child in data.get('data', {}).get('children', []):
            d = child.get('data', {})
            art = {
                'title': d.get('title', ''),
                'url': d.get('url', ''),
                'redditUrl': f'https://www.reddit.com{d.get("permalink", "")}',
                'description': (d.get('selftext', '') or '')[:300],
                'score': d.get('score', 0),
                'comments': d.get('num_comments', 0),
                'author': d.get('author', ''),
                'source': f'Reddit r/{subreddit}',
                'publishedAt': datetime.fromtimestamp(d.get('created_utc', 0)).isoformat() if d.get('created_utc') else '',
                'urlToImage': d.get('thumbnail', '') if d.get('thumbnail', '').startswith('http') else '',
            }
            aid = article_id(art['url'] or art['title'], art['title'])
            if not db_is_seen(aid):
                articles.append(art)
                db_save_article(aid, f'reddit_{subreddit}', art['title'], art['url'], art['score'], art)
                db_mark_seen(aid, f'reddit_{subreddit}')
            else:
                saved = db_get_article(aid)
                if saved:
                    saved['score'] = max(saved.get('score', 0), art['score'])
                    articles.append(saved)
        if not articles:
            articles = db_get_recent_articles(f'reddit_{subreddit}', page_size)
        set_cache(cache_key, articles)
        return articles
    except:
        articles = db_get_recent_articles(f'reddit_{subreddit}', page_size)
        if not articles:
            news = fetch_news('general', 1, 8)
            if news:
                for a in news:
                    a['source'] = a['source'] + f' (via r/{subreddit})'
                return news
            hn = fetch_hn_top(8)
            for a in hn:
                a['source'] = a['source'] + f' (fallback r/{subreddit})'
            articles = hn
        return articles

def fetch_og_image(url):
    if not url:
        return ''
    try:
        r = requests.get(url, timeout=5, headers={'User-Agent': 'Mozilla/5.0'})
        if r.status_code != 200:
            return ''
        body = r.text
        patterns = [
            r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"',
            r'<meta[^>]+name="twitter:image"[^>]+content="([^"]+)"',
            r'<meta[^>]+itemprop="image"[^>]+content="([^"]+)"',
        ]
        for pat in patterns:
            m = re.search(pat, body, re.IGNORECASE)
            if m:
                img = m.group(1)
                if img.startswith('//'):
                    img = 'https:' + img
                elif img.startswith('/'):
                    from urllib.parse import urlparse
                    parsed = urlparse(url)
                    img = f'{parsed.scheme}://{parsed.netloc}{img}'
                if img.startswith('http'):
                    return img
    except:
        pass
    return ''

def fetch_hn_top(page_size=30):
    cache_key = f'hn_top_{page_size}'

    db_articles = db_get_recent_articles('hn', page_size, min_score=1)
    if len(db_articles) >= page_size:
        return db_articles

    cached = get_cached(cache_key)
    if cached:
        return cached

    try:
        r = requests.get('https://hacker-news.firebaseio.com/v0/topstories.json', timeout=10)
        ids = r.json()[:page_size]
        articles = []
        new_titles = []
        for sid in ids:
            try:
                sr = requests.get(f'https://hacker-news.firebaseio.com/v0/item/{sid}.json', timeout=10)
                item = sr.json()
                if not item: continue
                og_image = ''
                if item.get('url'):
                    og_image = fetch_og_image(item['url'])
                art = {
                    'title': item.get('title', ''),
                    'url': item.get('url', f'https://news.ycombinator.com/item?id={sid}'),
                    'description': (item.get('text', '') or '')[:200],
                    'score': item.get('score', 0),
                    'comments': item.get('descendants', 0),
                    'author': item.get('by', ''),
                    'source': 'Hacker News',
                    'publishedAt': datetime.fromtimestamp(item.get('time', 0)).isoformat() if item.get('time') else '',
                    'urlToImage': og_image,
                    'bullet': '',
                    'questions': [],
                }
                aid = article_id(art['url'], art['title'])
                saved = db_get_article(aid)
                if saved:
                    art['bullet'] = saved.get('bullet', '')
                    art['questions'] = saved.get('questions', [])
                    articles.append(art)
                    art['score'] = max(art['score'], saved.get('score', 0))
                    db_save_article(aid, 'hn', art['title'], art['url'], art['score'], art)
                else:
                    articles.append(art)
                    new_titles.append((aid, art))
                    db_save_article(aid, 'hn', art['title'], art['url'], art['score'], art)
                    db_mark_seen(aid, 'hn')
            except:
                continue

        if new_titles and len(new_titles) > 2:
            titles = [a['title'] for _, a in new_titles[:6]]
            text = "\n".join([f"{i+1}. {t}" for i, t in enumerate(titles)])
            answer = ask_deepseek([
                {'role': 'system', 'content': 'Tu réponds uniquement avec des phrases séparées par des points-virgules. Pas d\'intro, pas de numéros, pas de tirets.'},
                {'role': 'user', 'content': f"Résume chaque article en UNE courte phrase de 10-15 mots:\n{text}\n\nRéponds uniquement avec les phrases séparées par des points-virgules:"}
            ])
            answer = answer.replace('\n', ';').replace('-', '').replace('•', '').replace('  ', ' ')
            bullets = [b.strip().lstrip('0123456789. ') for b in answer.split(';') if b.strip() and len(b.strip()) > 8]
            if not bullets:
                bullets = [l.strip().lstrip('0123456789.- ') for l in answer.split('.') if l.strip() and len(l.strip()) > 15]
            for i, (aid, art) in enumerate(new_titles[:6]):
                if i < len(bullets):
                    art['bullet'] = bullets[i]
                    db_save_article(aid, 'hn', art['title'], art['url'], art['score'], art)

            for i, (aid, art) in enumerate(new_titles[:6]):
                art['questions'] = []
                db_save_article(aid, 'hn', art['title'], art['url'], art['score'], art)

        if not articles:
            articles = db_get_recent_articles('hn', page_size)
        set_cache(cache_key, articles)
        return articles
    except:
        return db_get_recent_articles('hn', page_size)

def fetch_coingecko():
    cached = get_cached('coingecko')
    if cached: return cached
    dbc = db_get_metrics('coingecko', 120)
    if dbc: return dbc
    try:
        r = requests.get('https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum,solana,cardano,polkadot&vs_currencies=usd&include_24hr_change=true', timeout=10)
        result = {k: {'usd': v.get('usd', 0), 'change_24h': v.get('usd_24h_change', 0)} for k, v in r.json().items()}
        set_cache('coingecko', result)
        db_set_metrics('coingecko', result)
        return result
    except:
        return db_get_metrics('coingecko', 3600) or {}

def fetch_exchange_rates():
    cached = get_cached('exchangerates')
    if cached: return cached
    dbc = db_get_metrics('forex', 3600)
    if dbc: return dbc
    try:
        r = requests.get('https://api.exchangerate-api.com/v4/latest/USD', timeout=10)
        rates = r.json().get('rates', {})
        result = {k: rates[k] for k in ['EUR', 'GBP', 'JPY', 'CNY', 'CHF', 'CAD', 'AUD', 'INR'] if k in rates}
        set_cache('exchangerates', result)
        db_set_metrics('forex', result)
        return result
    except:
        return db_get_metrics('forex', 86400) or {}

def fetch_world_population():
    cached = get_cached('worldpop')
    if cached: return cached
    dbc = db_get_metrics('population', 86400)
    if dbc: return dbc
    fallback = [
        {'name': 'China', 'population': 1425000000},
        {'name': 'India', 'population': 1417000000},
        {'name': 'USA', 'population': 339000000},
        {'name': 'Indonesia', 'population': 277000000},
        {'name': 'Pakistan', 'population': 240000000},
        {'name': 'Nigeria', 'population': 223000000},
        {'name': 'Brazil', 'population': 216000000},
        {'name': 'Bangladesh', 'population': 172000000},
        {'name': 'Russia', 'population': 144000000},
        {'name': 'Mexico', 'population': 128000000},
    ]
    set_cache('worldpop', fallback)
    db_set_metrics('population', fallback)
    return fallback

def fetch_commodities():
    cached = get_cached('commodities')
    if cached: return cached
    dbc = db_get_metrics('commodities', 3600)
    if dbc: return dbc
    fallback = {'gold': 2330, 'silver': 29.5, 'oil': 78.5, 'natgas': 2.8, 'sp500': 5500}
    try:
        r = requests.get('https://api.metals.dev/v1/latest?api_key=demo&currency=USD', timeout=5)
        if r.status_code == 200:
            d = r.json()
            fallback['gold'] = d.get('metals', {}).get('gold', fallback['gold'])
            fallback['silver'] = d.get('metals', {}).get('silver', fallback['silver'])
    except:
        pass
    try:
        r = requests.get('https://api.api-ninjas.com/v1/commodityprice?name=crude_oil', timeout=5)
        if r.status_code == 200:
            d = r.json()
            fallback['oil'] = d.get('price', fallback['oil'])
    except:
        pass
    set_cache('commodities', fallback)
    db_set_metrics('commodities', fallback)
    return fallback

def fetch_stock_indices():
    cached = get_cached('stock_indices')
    if cached: return cached
    dbc = db_get_metrics('stock_indices', 3600)
    if dbc: return dbc
    fallback = {'S&P 500': 5500, 'Nasdaq': 17500, 'Dow Jones': 39000, 'VIX': 14.5, 'BTC Dominance': 52}
    set_cache('stock_indices', fallback)
    db_set_metrics('stock_indices', fallback)
    return fallback

def fetch_gdp():
    cached = get_cached('gdp')
    if cached: return cached
    dbc = db_get_metrics('gdp', 86400)
    if dbc: return dbc
    fallback = [
        {'country': 'USA', 'gdp': 27360}, {'country': 'China', 'gdp': 17700}, {'country': 'Germany', 'gdp': 4430},
        {'country': 'Japan', 'gdp': 4230}, {'country': 'India', 'gdp': 3730}, {'country': 'UK', 'gdp': 3340},
        {'country': 'France', 'gdp': 3030}, {'country': 'Brazil', 'gdp': 2170},
    ]
    set_cache('gdp', fallback)
    db_set_metrics('gdp', fallback)
    return fallback

def fetch_country_stats():
    cached = get_cached('country_stats')
    if cached: return cached
    dbc = db_get_metrics('country_stats', 86400)
    if dbc: return dbc
    fallback = {
        'total_countries': 195, 'total_population': 8100000000,
        'median_age': 31, 'avg_life_exp': 73.4,
        'birth_rate': 17.5, 'death_rate': 7.7,
        'urban_pop_pct': 57, 'internet_users': 5400000000,
    }
    set_cache('country_stats', fallback)
    db_set_metrics('country_stats', fallback)
    return fallback

def fetch_energy():
    cached = get_cached('energy')
    if cached: return cached
    dbc = db_get_metrics('energy', 86400)
    if dbc: return dbc
    fallback = {
        'world_consumption_twh': 25000, 'renewable_pct': 29,
        'solar_pct': 5.5, 'wind_pct': 7.8, 'hydro_pct': 15.2, 'nuclear_pct': 10.1,
        'oil_pct': 30.5, 'coal_pct': 26.9, 'gas_pct': 24.0,
    }
    set_cache('energy', fallback)
    db_set_metrics('energy', fallback)
    return fallback

def fetch_internet():
    cached = get_cached('internet')
    if cached: return cached
    dbc = db_get_metrics('internet', 86400)
    if dbc: return dbc
    fallback = {
        'total_users': 5400000000, 'mobile_subscriptions': 8500000000,
        'websites': 1100000000, 'emails_per_day': 347000000000,
        'google_searches_day': 8500000000, 'youtube_minutes_day': 1000000000,
        'tweets_per_day': 500000000, 'whatsapp_msgs_day': 100000000000,
    }
    set_cache('internet', fallback)
    db_set_metrics('internet', fallback)
    return fallback

def fetch_space():
    cached = get_cached('space')
    if cached: return cached
    dbc = db_get_metrics('space', 86400)
    if dbc: return dbc
    fallback = {
        'satellites_orbiting': 11000, 'astronauts_in_space': 10,
        'total_space_travelers': 676, 'moon_landings': 6,
        'iss_expeditions': 70, 'mars_rovers': 5,
        'space_agency_budget_b': 250,
    }
    set_cache('space', fallback)
    db_set_metrics('space', fallback)
    return fallback

def fetch_environment():
    cached = get_cached('environment')
    if cached: return cached
    dbc = db_get_metrics('environment', 86400)
    if dbc: return dbc
    fallback = {
        'co2_ppm': 423, 'global_temp_anomaly_c': 1.45,
        'deforestation_ha_year': 10000000,
        'plastic_ocean_tonnes_year': 11000000,
        'species_endangered': 42000,
        'renewable_energy_pct': 29,
    }
    set_cache('environment', fallback)
    db_set_metrics('environment', fallback)
    return fallback

def fetch_global_wealth():
    cached = get_cached('global_wealth')
    if cached: return cached
    dbc = db_get_metrics('global_wealth', 86400)
    if dbc: return dbc
    fallback = {
        'total_wealth_trillion': 454,
        'avg_wealth_per_adult': 87000,
        'median_wealth_per_adult': 8600,
        'billionaires': 2781,
        'millionaires': 59400000,
        'wealth_inequality_gini': 0.89,
        'global_debt_trillion': 307,
    }
    set_cache('global_wealth', fallback)
    db_set_metrics('global_wealth', fallback)
    return fallback

def fetch_weather_global():
    cached = get_cached('weather_global')
    if cached: return cached
    dbc = db_get_metrics('weather_global', 1800)
    if dbc: return dbc
    try:
        cities = ['London', 'Paris', 'Tokyo', 'New+York', 'Beijing', 'Sydney', 'Moscow', 'Dubai', 'Singapore', 'Cairo']
        result = []
        for city in cities:
            try:
                r = requests.get(f'https://wttr.in/{city}?format=j1', timeout=5)
                d = r.json()
                cc = d.get('current_condition', [{}])[0]
                result.append({
                    'city': city.replace('+', ' '),
                    'temp': cc.get('temp_C', '?'),
                    'desc': cc.get('weatherDesc', [{}])[0].get('value', ''),
                    'humidity': cc.get('humidity', '?'),
                    'wind': cc.get('windspeedKmph', '?'),
                })
            except:
                continue
        if result:
            set_cache('weather_global', result)
            db_set_metrics('weather_global', result)
            return result
    except:
        pass
    return db_get_metrics('weather_global', 7200) or []

def fetch_earthquakes():
    cached = get_cached('earthquakes')
    if cached: return cached
    dbc = db_get_metrics('earthquakes', 1800)
    if dbc: return dbc
    try:
        r = requests.get('https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson', timeout=10)
        data = r.json()
        quakes = []
        for f in data.get('features', [])[:10]:
            props = f.get('properties', {})
            coords = f.get('geometry', {}).get('coordinates', [0, 0])
            quakes.append({
                'mag': props.get('mag', 0),
                'place': props.get('place', 'Unknown'),
                'time': datetime.fromtimestamp(props.get('time', 0) / 1000).isoformat() if props.get('time') else '',
                'depth': round(coords[2], 1) if len(coords) > 2 else 0,
            })
        set_cache('earthquakes', quakes)
        db_set_metrics('earthquakes', quakes)
        return quakes
    except:
        return db_get_metrics('earthquakes', 7200) or []

def fetch_iss_position():
    cached = get_cached('iss')
    if cached: return cached
    try:
        r = requests.get('https://api.wheretheiss.at/v1/satellites/25544', timeout=5)
        d = r.json()
        result = {'lat': d.get('latitude', 0), 'lon': d.get('longitude', 0), 'alt': d.get('altitude', 0), 'vel': d.get('velocity', 0)}
        set_cache('iss', result)
        return result
    except:
        return {}

def fetch_world_time():
    cached = get_cached('worldtime')
    if cached: return cached
    dbc = db_get_metrics('worldclock', 60)
    if dbc: return dbc
    now = datetime.utcnow()
    fallback = {
        'Europe/London': now.isoformat(),
        'Europe/Paris': now.isoformat(),
        'America/New_York': now.isoformat(),
        'Asia/Tokyo': now.isoformat(),
        'Asia/Shanghai': now.isoformat(),
    }
    try:
        timezones = ['Europe/London', 'Europe/Paris', 'America/New_York', 'Asia/Tokyo', 'Asia/Shanghai']
        result = {}
        for tz in timezones:
            try:
                r = requests.get(f'https://worldtimeapi.org/api/timezone/{tz}', timeout=5)
                d = r.json()
                result[tz] = d.get('datetime', '')[:19]
            except:
                off = {'Europe/London': 1, 'Europe/Paris': 2, 'America/New_York': -4, 'Asia/Tokyo': 9, 'Asia/Shanghai': 8}
                dt = now + timedelta(hours=off.get(tz, 0))
                result[tz] = dt.isoformat()
        set_cache('worldtime', result)
        db_set_metrics('worldclock', result)
        return result
    except:
        set_cache('worldtime', fallback)
        db_set_metrics('worldclock', fallback)
        return fallback

def ask_deepseek(messages):
    if not DEEPSEEK_API_KEY:
        return "DeepSeek API key not configured."
    try:
        r = requests.post(f"{DEEPSEEK_API_URL}/v1/chat/completions",
            headers={'Authorization': f'Bearer {DEEPSEEK_API_KEY}', 'Content-Type': 'application/json'},
            json={'model': 'deepseek-v4-flash', 'messages': messages, 'temperature': 0.7, 'max_tokens': 500},
            timeout=30)
        return r.json().get('choices', [{}])[0].get('message', {}).get('content', '')
    except:
        return "Error."

@app.route('/news')
def get_news():
    category = request.args.get('category', 'general')
    articles = fetch_news(category, 1, int(request.args.get('pageSize', 5)))
    return jsonify({'articles': articles, 'category': category})

@app.route('/news/categories')
def get_categories():
    return jsonify({'categories': NEWS_CATEGORIES})

@app.route('/news/dashboard')
def get_dashboard():
    results = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = {
            ex.submit(fetch_hn_top, 30): 'hn_top',
            ex.submit(fetch_news, 'general', 1, 4): 'general',
            ex.submit(fetch_news, 'world', 1, 4): 'world',
            ex.submit(fetch_news, 'technology', 1, 4): 'technology',
            ex.submit(fetch_news, 'science', 1, 4): 'science',
            ex.submit(fetch_news, 'business', 1, 4): 'business',
            ex.submit(fetch_coingecko): 'crypto',
            ex.submit(fetch_exchange_rates): 'forex',
            ex.submit(fetch_world_population): 'population',
            ex.submit(fetch_world_time): 'worldclock',
        }
        for f in as_completed(futs):
            key = futs[f]
            try:
                val = f.result()
                if val:
                    if key == 'population' and isinstance(val, list):
                        results[key] = val[:5]
                    else:
                        results[key] = val
            except:
                pass
    return jsonify(results)

@app.route('/news/hn')
def get_hn():
    return jsonify({'articles': fetch_hn_top(int(request.args.get('pageSize', 30)))})

@app.route('/news/reddit')
def get_reddit():
    sub = request.args.get('subreddit', 'news')
    return jsonify({'articles': fetch_reddit_top(sub, int(request.args.get('pageSize', 15))), 'subreddit': sub})

@app.route('/news/metrics')
def get_metrics():
    usage = db_get_newsapi_usage(today_str())
    results = {'newsapi': {'used': usage, 'remaining': max(0, 100 - usage)}}

    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {
            ex.submit(fetch_coingecko): 'crypto',
            ex.submit(fetch_exchange_rates): 'forex',
            ex.submit(fetch_world_population): 'population',
            ex.submit(fetch_world_time): 'worldclock',
            ex.submit(fetch_hn_top, 30): 'hn',
            ex.submit(fetch_commodities): 'commodities',
            ex.submit(fetch_stock_indices): 'stocks',
            ex.submit(fetch_earthquakes): 'earthquakes',
            ex.submit(fetch_iss_position): 'iss',
            ex.submit(fetch_gdp): 'gdp',
            ex.submit(fetch_country_stats): 'country_stats',
            ex.submit(fetch_energy): 'energy',
            ex.submit(fetch_internet): 'internet',
            ex.submit(fetch_space): 'space',
            ex.submit(fetch_environment): 'environment',
            ex.submit(fetch_global_wealth): 'global_wealth',
            ex.submit(fetch_weather_global): 'weather',
        }
        for f in as_completed(futs):
            key = futs[f]
            try:
                val = f.result()
                if not val: continue
                if key == 'population' and isinstance(val, list):
                    results[key] = val[:5]
                elif key == 'hn' and isinstance(val, list):
                    results['hackernews'] = {
                        'total_articles': len(val),
                        'total_score': sum(a.get('score', 0) for a in val),
                        'avg_score': round(sum(a.get('score', 0) for a in val) / max(len(val), 1), 1),
                    }
                else:
                    results[key] = val
            except:
                pass

    return jsonify(results)



if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
