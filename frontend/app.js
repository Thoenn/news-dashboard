const API = '/news/api';
const SCREENSHOT_API = 'https://api.microlink.io';
let allArticles = [];
let currentCategory = 'dashboard';
let refreshTimer = null;
async function apiFetch(path, opts = {}) {
    const r = await fetch(`${API}${path}`, opts);
    return r.json();
}

async function refreshAll() {
    document.getElementById('mainContent').innerHTML = '<div class="loading">Chargement...</div>';
    resetRefreshTimer();
    await loadDashboard();
}

function resetRefreshTimer() {
    if (refreshTimer) clearInterval(refreshTimer);
    refreshTimer = setInterval(async () => {
        if (currentCategory === 'dashboard') await loadDashboard();
        else if (currentCategory === 'metrics') await loadMetrics();
    }, 3600000);
}

async function loadDashboard() {
    const data = await apiFetch('/news/dashboard');
    if (!data) return;
    allArticles = Object.values(data).flat().filter(a => typeof a === 'object' && a.title);
    renderDashboard(data);
    renderTicker(data);
    renderStats(data);
}

function formatLabel(key) {
    const labels = {
        'hn_top': 'Hacker News',
        'reddit_news': 'Reddit r/news',
        'reddit_worldnews': 'Reddit r/worldnews',
        'reddit_technology': 'Reddit r/technology',
        'general': 'General',
        'world': 'World',
        'technology': 'Technology',
        'crypto': 'Crypto',
        'forex': 'Forex',
        'population': 'Population',
        'worldclock': 'World Clock',
    };
    return labels[key] || key.charAt(0).toUpperCase() + key.slice(1).replace('_', ' ');
}

function renderDashboard(data) {
    const main = document.getElementById('mainContent');
    let html = '<div class="dashboard">';
    const order = ['hn_top', 'general', 'world', 'technology', 'science', 'business'];

    for (const cat of order) {
        const articles = data[cat];
        if (!articles || !Array.isArray(articles) || !articles.length) continue;
        const label = formatLabel(cat);
        let maxScore = 0;
        articles.forEach(a => { if (a.score > maxScore) maxScore = a.score; });

        const isHN = cat === 'hn_top';
        html += `<div class="dash-section ${isHN ? 'hn-section' : ''}"><h2>${label}</h2>`;
        const maxCards = isHN ? 6 : 5;
        articles.slice(0, maxCards).forEach(a => {
            let img = a.urlToImage || '';
            if (!img && a.url) {
                img = `${SCREENSHOT_API}/?url=${encodeURIComponent(a.url)}&screenshot=true&meta=false&embed=screenshot.url`;
            }
            const title = a.title || '';
            const source = a.source || '';
            const url = a.url || '#';
            const time = a.publishedAt ? new Date(a.publishedAt).toLocaleString() : '';
            const isReddit = cat.startsWith('reddit');
            const score = a.score || 0;
            const comments = a.comments || 0;
            const barPct = maxScore > 0 ? Math.round((score / maxScore) * 100) : 0;

            const bullet = isHN && a.bullet ? a.bullet : '';
            html += `
                <div class="dash-card ${isHN ? 'hn-card' : ''}" onclick="openArticle('${url.replace(/'/g, "\\'")}')">
                    <div class="card-body">
                        <div class="card-title">${title.replace(/</g,'&lt;')}</div>
                        ${bullet ? `<div class="hn-bullets">${bullet.replace(/</g,'&lt;')}</div>` : ''}
                        <div class="card-meta">
                            <span class="card-source">${source}</span>
                            ${score ? `<span class="card-score-wrap"><span class="card-score-bar"><span class="card-score-fill" style="width:${barPct}%"></span></span><span class="card-score-label">${score}</span></span>` : ''}
                            ${comments ? `💬${comments}` : ''}
                            ${time ? `<span class="card-time"> ${time}</span>` : ''}
                        </div>

                    </div>
                </div>`;
        });
        html += '</div>';
    }

    html += '</div>';
    main.innerHTML = html;
}

function renderTicker(data) {
    const ticker = document.getElementById('ticker');
    const items = [];

    if (data.hn_top) data.hn_top.slice(0, 8).forEach(a => {
        if (a.title) items.push({text: a.title, url: a.url, source: 'HN'});
    });
    if (data.reddit_news) data.reddit_news.slice(0, 4).forEach(a => {
        if (a.title) items.push({text: a.title, url: a.url, source: 'Reddit'});
    });
    if (data.general) data.general.forEach(a => {
        if (a.title) items.push({text: a.title, url: a.url, source: a.source});
    });
    if (data.crypto && typeof data.crypto === 'object') {
        for (const [coin, info] of Object.entries(data.crypto)) {
            const ch = info.change_24h || 0;
            items.push({text: `${coin.toUpperCase()} $${info.usd} (${ch > 0 ? '+' : ''}${ch.toFixed(2)}%)`, url: '', source: 'Crypto'});
        }
    }

    items.sort(() => Math.random() - 0.5);
    const doubled = [...items, ...items, ...items];
    ticker.innerHTML = doubled.map(a =>
        a.url ? `<span>${a.text.replace(/</g,'&lt;')} <a href="${a.url}" target="_blank">[${a.source}]</a></span>`
              : `<span style="color:var(--accent3)">${a.text.replace(/</g,'&lt;')} <span style="color:var(--text3)">[${a.source}]</span></span>`
    ).join(' ');
}

function renderStats(data) {
    const articles = [];
    ['hn_top', 'general', 'world', 'technology', 'science', 'business'].forEach(k => {
        if (data[k] && Array.isArray(data[k])) articles.push(...data[k]);
    });
    const sources = new Set(articles.map(a => (a.source || '')).filter(Boolean));
    document.getElementById('statTotal').textContent = `Articles: ${articles.length}`;
    document.getElementById('statSources').textContent = `Sources: ${sources.size}`;
    document.getElementById('statUpdated').textContent = `Mis à jour: ${new Date().toLocaleTimeString()}`;
}

function openArticle(url) { if (url) window.open(url, '_blank'); }

function metricChart(header, color, items, labelKey, valKey, valFormat, maxValCalc) {
    let html = `<div class="metric-card metric-chart"><div class="metric-header" style="color:${color}">${header}</div><div class="chart-svg">`;
    items.forEach(item => {
        const label = typeof labelKey === 'function' ? labelKey(item) : item[labelKey];
        const val = typeof valKey === 'function' ? valKey(item) : item[valKey];
        const maxV = typeof maxValCalc === 'function' ? maxValCalc(items) : maxValCalc;
        const pct = maxV > 0 ? Math.round((val / maxV) * 80) : 0;
        const fmt = typeof valFormat === 'function' ? valFormat(val, item) : valFormat;
        html += `<svg width="100%" height="16" style="display:block;margin:1px 0"><rect x="65" y="0" width="${pct}" height="14" rx="2" fill="${color}" opacity="0.35"/><text x="62" y="11" text-anchor="end" font-size="9" fill="var(--text2)">${label}</text><text x="${70 + pct}" y="11" font-size="9" fill="var(--accent4)">${fmt}</text></svg>`;
    });
    html += `</div></div>`;
    return html;
}

function metricStat(header, color, items) {
    let html = `<div class="metric-card"><div class="metric-header" style="color:${color}">${header}</div><div class="metric-bars">`;
    items.forEach(([k, v]) => {
        html += `<div class="metric-stat">${k}: <span class="metric-num">${v}</span></div>`;
    });
    html += `</div></div>`;
    return html;
}

async function loadMetrics() {
    const main = document.getElementById('mainContent');
    main.innerHTML = '<div class="loading">Chargement des métriques...</div>';
    const data = await apiFetch('/news/metrics');
    if (!data) return;

    let html = '<div class="metrics-dashboard"><div class="metrics-grid">';

    html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent)">🌍 World Metrics</div><div class="metric-time">${new Date().toLocaleString()}</div></div>`;

    if (data.crypto) {
        const maxCh = Math.max(...Object.values(data.crypto).map(c => Math.abs(c.change_24h || 0)), 0.1);
        html += `<div class="metric-card metric-chart"><div class="metric-header" style="color:var(--accent4)">₿ Crypto</div><div class="chart-svg">`;
        Object.entries(data.crypto).forEach(([coin, info]) => {
            const ch = info.change_24h || 0;
            const pct = Math.round((Math.abs(ch) / maxCh) * 60);
            const cls = ch >= 0 ? 'lime' : 'orange';
            html += `<svg width="100%" height="16" style="display:block;margin:1px 0"><rect x="70" y="0" width="${pct}" height="14" rx="2" fill="${cls}" opacity="0.5"/><text x="68" y="11" text-anchor="end" font-size="9" fill="var(--accent)">${coin.toUpperCase()}</text><text x="${75 + pct}" y="11" font-size="9" fill="var(--text)">$${info.usd}</text><text x="${140 + pct}" y="11" font-size="9" fill="${cls}">${ch > 0 ? '+' : ''}${ch.toFixed(1)}%</text></svg>`;
        });
        html += `</div></div>`;
    }

    if (data.stocks) {
        const vals = Object.values(data.stocks).filter(v => typeof v === 'number');
        const maxVal = Math.max(...vals, 1);
        html += `<div class="metric-card metric-chart"><div class="metric-header" style="color:var(--accent)">📈 Stock Indices</div><div class="chart-svg">`;
        Object.entries(data.stocks).forEach(([idx, val]) => {
            if (typeof val !== 'number') return;
            const pct = Math.round((val / maxVal) * 80);
            html += `<svg width="100%" height="16" style="display:block;margin:1px 0"><rect x="100" y="0" width="${pct}" height="14" rx="2" fill="var(--accent)" opacity="0.4"/><text x="97" y="11" text-anchor="end" font-size="9" fill="var(--text2)">${idx}</text><text x="${105 + pct}" y="11" font-size="9" fill="var(--accent4)">${val.toLocaleString()}</text></svg>`;
        });
        html += `</div></div>`;
    }

    if (data.commodities) {
        const vals = Object.values(data.commodities).filter(v => typeof v === 'number');
        const maxVal = Math.max(...vals, 1);
        const labels = {'gold': 'Gold', 'silver': 'Silver', 'oil': 'Oil', 'natgas': 'Nat Gas', 'sp500': 'S&P500'};
        html += `<div class="metric-card metric-chart"><div class="metric-header" style="color:var(--accent2)">🛢 Commodities</div><div class="chart-svg">`;
        Object.entries(data.commodities).forEach(([key, val]) => {
            if (typeof val !== 'number') return;
            const pct = Math.round((val / maxVal) * 80);
            const label = labels[key] || key;
            html += `<svg width="100%" height="16" style="display:block;margin:1px 0"><rect x="65" y="0" width="${pct}" height="14" rx="2" fill="var(--accent2)" opacity="0.4"/><text x="62" y="11" text-anchor="end" font-size="9" fill="var(--text2)">${label}</text><text x="${70 + pct}" y="11" font-size="9" fill="var(--accent4)">$${val.toLocaleString()}</text></svg>`;
        });
        html += `</div></div>`;
    }

    if (data.forex) {
        html += metricStat('💱 Forex', 'var(--accent)', Object.entries(data.forex).map(([c, r]) => [`USD/${c}`, r]));
    }

    if (data.iss) {
        const iss = data.iss;
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent3)">🛰 ISS</div>`;
        html += `<div class="metric-stat">Lat: <span class="metric-num">${(iss.lat || 0).toFixed(2)}°</span></div>`;
        html += `<div class="metric-stat">Lon: <span class="metric-num">${(iss.lon || 0).toFixed(2)}°</span></div>`;
        html += `<div class="metric-stat">Alt: <span class="metric-num">${(iss.alt || 0).toFixed(1)} km</span></div>`;
        html += `<div class="metric-stat">Vel: <span class="metric-num">${(iss.vel || 0).toFixed(0)} km/h</span></div></div>`;
    }

    if (data.weather && data.weather.length) {
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent)">🌤 Weather</div><div class="metric-bars">`;
        data.weather.slice(0, 8).forEach(w => {
            html += `<div class="metric-stat">${w.city}: <span class="metric-num">${w.temp}°C</span> ${w.desc || ''}</div>`;
        });
        html += `</div></div>`;
    }

    if (data.population && data.population.length) {
        const maxPop = Math.max(...data.population.map(p => p.population || 0), 1);
        html += metricChart('👥 Population', 'var(--accent3)', data.population,
            p => p.name, p => p.population, (v => (v / 1000000).toFixed(0) + 'M'), maxPop);
    }

    if (data.gdp && data.gdp.length) {
        const maxGdp = Math.max(...data.gdp.map(g => g.gdp || 0), 1);
        html += metricChart('💰 GDP (B$)', 'var(--accent4)', data.gdp,
            g => g.country, g => g.gdp, v => v.toLocaleString() + 'B', maxGdp);
    }

    if (data.country_stats) {
        const cs = data.country_stats;
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent3)">🌎 World Stats</div><div class="metric-bars">`;
        html += `<div class="metric-stat">Pays: <span class="metric-num">${cs.total_countries}</span></div>`;
        html += `<div class="metric-stat">Population: <span class="metric-num">${(cs.total_population / 1e9).toFixed(1)}B</span></div>`;
        html += `<div class="metric-stat">Age médian: <span class="metric-num">${cs.median_age}</span></div>`;
        html += `<div class="metric-stat">Espérance vie: <span class="metric-num">${cs.avg_life_exp}</span></div>`;
        html += `<div class="metric-stat">Natalité: <span class="metric-num">${cs.birth_rate}/1000</span></div>`;
        html += `<div class="metric-stat">Mortalité: <span class="metric-num">${cs.death_rate}/1000</span></div>`;
        html += `<div class="metric-stat">Urbain: <span class="metric-num">${cs.urban_pop_pct}%</span></div>`;
        html += `<div class="metric-stat">Internet: <span class="metric-num">${(cs.internet_users / 1e9).toFixed(1)}B</span></div></div></div>`;
    }

    if (data.energy) {
        const en = data.energy;
        html += `<div class="metric-card metric-chart"><div class="metric-header" style="color:var(--accent2)">⚡ Energy Mix</div><div class="chart-svg">`;
        const sources = [
            ['Oil', en.oil_pct || 0], ['Coal', en.coal_pct || 0], ['Gas', en.gas_pct || 0],
            ['Hydro', en.hydro_pct || 0], ['Nuclear', en.nuclear_pct || 0],
            ['Wind', en.wind_pct || 0], ['Solar', en.solar_pct || 0],
        ];
        sources.forEach(([name, pct]) => {
            html += `<svg width="100%" height="14" style="display:block;margin:1px 0"><rect x="55" y="0" width="${Math.round(pct * 1.5)}" height="12" rx="2" fill="var(--accent2)" opacity="0.4"/><text x="52" y="10" text-anchor="end" font-size="8" fill="var(--text2)">${name}</text><text x="${60 + Math.round(pct * 1.5)}" y="10" font-size="8" fill="var(--accent4)">${pct}%</text></svg>`;
        });
        html += `<div class="metric-stat" style="margin-top:2px">Total: <span class="metric-num">${(en.world_consumption_twh || 0).toLocaleString()} TWh</span></div>`;
        html += `</div></div>`;
    }

    if (data.internet) {
        const net = data.internet;
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent)">🌐 Internet</div><div class="metric-bars">`;
        html += `<div class="metric-stat">Utilisateurs: <span class="metric-num">${(net.total_users / 1e9).toFixed(1)}B</span></div>`;
        html += `<div class="metric-stat">Sites web: <span class="metric-num">${(net.websites / 1e9).toFixed(1)}B</span></div>`;
        html += `<div class="metric-stat">Emails/jour: <span class="metric-num">${(net.emails_per_day / 1e9).toFixed(0)}B</span></div>`;
        html += `<div class="metric-stat">Recherches Google/j: <span class="metric-num">${(net.google_searches_day / 1e9).toFixed(1)}B</span></div>`;
        html += `<div class="metric-stat">YouTube min/j: <span class="metric-num">${(net.youtube_minutes_day / 1e9).toFixed(0)}B</span></div>`;
        html += `<div class="metric-stat">WhatsApp msg/j: <span class="metric-num">${(net.whatsapp_msgs_day / 1e9).toFixed(0)}B</span></div></div></div>`;
    }

    if (data.space) {
        const sp = data.space;
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent3)">🚀 Space</div><div class="metric-bars">`;
        html += `<div class="metric-stat">Satellites: <span class="metric-num">${sp.satellites_orbiting}</span></div>`;
        html += `<div class="metric-stat">Astronautes en orbite: <span class="metric-num">${sp.astronauts_in_space}</span></div>`;
        html += `<div class="metric-stat">Voyageurs spatiaux: <span class="metric-num">${sp.total_space_travelers}</span></div>`;
        html += `<div class="metric-stat">Alunissages: <span class="metric-num">${sp.moon_landings}</span></div>`;
        html += `<div class="metric-stat">Expéditions ISS: <span class="metric-num">${sp.iss_expeditions}</span></div>`;
        html += `<div class="metric-stat">Rovers Mars: <span class="metric-num">${sp.mars_rovers}</span></div></div></div>`;
    }

    if (data.environment) {
        const env = data.environment;
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent2)">🌿 Environment</div><div class="metric-bars">`;
        html += `<div class="metric-stat">CO₂: <span class="metric-num">${env.co2_ppm} ppm</span></div>`;
        html += `<div class="metric-stat">Anomalie temp: <span class="metric-num">+${env.global_temp_anomaly_c}°C</span></div>`;
        html += `<div class="metric-stat">Déforestation/an: <span class="metric-num">${(env.deforestation_ha_year / 1e6).toFixed(1)}M ha</span></div>`;
        html += `<div class="metric-stat">Plastique océan/an: <span class="metric-num">${(env.plastic_ocean_tonnes_year / 1e6).toFixed(1)}M t</span></div>`;
        html += `<div class="metric-stat">Espèces menacées: <span class="metric-num">${env.species_endangered}</span></div></div></div>`;
    }

    if (data.global_wealth) {
        const w = data.global_wealth;
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent4)">💰 Global Wealth</div><div class="metric-bars">`;
        html += `<div class="metric-stat">Total: <span class="metric-num">$${w.total_wealth_trillion}T</span></div>`;
        html += `<div class="metric-stat">Moy./adulte: <span class="metric-num">$${w.avg_wealth_per_adult.toLocaleString()}</span></div>`;
        html += `<div class="metric-stat">Médian/adulte: <span class="metric-num">$${w.median_wealth_per_adult.toLocaleString()}</span></div>`;
        html += `<div class="metric-stat">Milliardaires: <span class="metric-num">${w.billionaires}</span></div>`;
        html += `<div class="metric-stat">Millionnaires: <span class="metric-num">${(w.millionaires / 1e6).toFixed(0)}M</span></div>`;
        html += `<div class="metric-stat">Dette globale: <span class="metric-num">$${w.global_debt_trillion}T</span></div></div></div>`;
    }

    if (data.earthquakes && data.earthquakes.length) {
        const maxMag = Math.max(...data.earthquakes.map(e => e.mag || 0), 1);
        html += `<div class="metric-card metric-chart"><div class="metric-header" style="color:var(--accent2)">🌋 Earthquakes</div><div class="chart-svg">`;
        data.earthquakes.slice(0, 8).forEach(eq => {
            const mag = eq.mag || 0;
            const place = eq.place || '';
            const depth = eq.depth || 0;
            const pct = Math.round((mag / maxMag) * 60);
            const magColor = mag >= 5 ? 'orange' : mag >= 4 ? 'gold' : 'lime';
            html += `<svg width="100%" height="16" style="display:block;margin:1px 0"><rect x="0" y="0" width="${pct}" height="14" rx="2" fill="${magColor}" opacity="0.4"/><text x="${pct + 4}" y="11" font-size="8" fill="var(--text)">M${mag.toFixed(1)} ${place.substring(0, 25)} ${depth}km</text></svg>`;
        });
        html += `</div></div>`;
    }

    if (data.hackernews) {
        const hn = data.hackernews;
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent2)">📰 HN</div>`;
        html += `<div class="metric-stat"><span class="metric-num">${hn.total_articles}</span> articles</div>`;
        html += `<div class="metric-stat"><span class="metric-num">${hn.avg_score}</span> score moy.</div>`;
        html += `<div class="metric-stat"><span class="metric-num">${hn.total_score}</span> score total</div></div>`;
    }

    if (data.newsapi) {
        const pct = Math.round(((data.newsapi.used || 0) / 100) * 100);
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent2)">📊 NewsAPI</div>`;
        html += `<div class="metric-row"><span>Utilisé</span><span class="metric-val">${data.newsapi.used}</span></div>`;
        html += `<div class="metric-row"><span>Restant</span><span class="metric-val">${data.newsapi.remaining}</span></div>`;
        html += `<div class="metric-bar-wrap"><div class="metric-bar"><div class="metric-bar-fill" style="width:${pct}%"></div></div></div></div>`;
    }

    if (data.worldclock) {
        html += `<div class="metric-card"><div class="metric-header" style="color:var(--accent)">🕐 Clock</div><div class="metric-bars">`;
        for (const [tz, dt] of Object.entries(data.worldclock)) {
            const short = tz.split('/').pop().replace('_', ' ');
            html += `<div class="metric-stat">${short}: <span class="metric-num">${dt ? dt.split('T')[1]?.split('.')[0] || dt : ''}</span></div>`;
        }
        html += `</div></div>`;
    }

    html += '</div></div>';
    main.innerHTML = html;
}

async function loadSection(section) {
    currentCategory = section;
    document.querySelectorAll('.cat-btn').forEach(b => b.classList.remove('active'));
    const btn = document.querySelector(`.cat-btn[data-cat="${section}"]`);
    if (btn) btn.classList.add('active');

    if (section === 'dashboard') { await loadDashboard(); return; }
    if (section === 'metrics') { await loadMetrics(); return; }

    const main = document.getElementById('mainContent');
    main.innerHTML = '<div class="loading">Chargement...</div>';

    let articles = [];
    if (section === 'hn') {
        const data = await apiFetch('/news/hn?pageSize=30');
        articles = data.articles || [];
    } else {
        const data = await apiFetch(`/news?category=${section}&pageSize=10`);
        articles = data.articles || [];
    }
    allArticles = articles;

    let html = '<div class="articles-grid">';
    articles.forEach(a => {
        let img = a.urlToImage || '';
        if (!img && a.url) img = `${SCREENSHOT_API}/?url=${encodeURIComponent(a.url)}&screenshot=true&meta=false&embed=screenshot.url`;
        const title = a.title || '';
        const desc = a.description || '';
        const source = a.source || '';
        const url = a.url || '#';
        const time = a.publishedAt ? new Date(a.publishedAt).toLocaleString() : '';
        const bullet = (section === 'hn' && a.bullet) ? a.bullet : '';
        html += `
            <div class="article-card" onclick="openArticle('${url.replace(/'/g, "\\'")}')">
                ${img ? `<img src="${img}" alt="" loading="lazy" onerror="this.style.display='none'">` : ''}
                <div class="card-content">
                    <h3>${title.replace(/</g,'&lt;')}</h3>
                    ${bullet ? `<div class="hn-bullets" style="margin-bottom:0.3rem">${bullet.replace(/</g,'&lt;')}</div>` : ''}
                    <p>${desc.replace(/</g,'&lt;')}</p>
                    <div class="card-footer">
                        <span>${source} &middot; ${time}</span>
                    </div>
                </div>
            </div>`;
    });
    html += '</div>';
    main.innerHTML = html;
}

function loadCategories() {
    const nav = document.getElementById('categories');
    const cats = [
        {id: 'dashboard', label: 'Dashboard'},
        {id: 'metrics', label: 'Metrics'},
        {id: 'hn', label: 'HN'},
        {id: 'general', label: 'General'},
        {id: 'world', label: 'World'},
        {id: 'technology', label: 'Technology'},
        {id: 'science', label: 'Science'},
        {id: 'business', label: 'Business'},
    ];
    nav.innerHTML = cats.map(c =>
        `<button class="cat-btn ${c.id === 'dashboard' ? 'active' : ''}" data-cat="${c.id}" onclick="loadSection('${c.id}')">${c.label}</button>`
    ).join('');
}

async function init() {
    loadCategories();
    await loadDashboard();
    resetRefreshTimer();
}
init();
