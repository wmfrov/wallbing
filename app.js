(function() {
  'use strict';

  var BATCH_SIZE = 48;
  var THUMB_RE = /(_UHD\.jpg|_\d+x\d+\.jpg)/i;
  var DIMS = ['subject', 'mood', 'season', 'tod', 'country', 'market', 'color_bucket'];

  var subjectOrder = [
    'landscape', 'mountain', 'ocean', 'lake', 'river', 'forest',
    'desert', 'cave', 'island', 'city', 'architecture', 'bridge', 'castle', 'ruins',
    'animal', 'bird', 'flower', 'garden', 'farm', 'snow', 'ice', 'aurora', 'two_animals'
  ];
  var subjectLabels = { two_animals: 'Two animals' };
  var marketLabels = {
    US: 'United States', CA: 'Canada', GB: 'United Kingdom', IN: 'India', DE: 'Germany',
    FR: 'France', IT: 'Italy', ES: 'Spain', BR: 'Brazil', JP: 'Japan', CN: 'China', ROW: 'Rest of world'
  };
  var todOrder = ['dawn', 'day', 'dusk', 'night'];
  var seasonOrder = ['spring', 'summer', 'autumn', 'winter'];

  var gridEl = document.getElementById('grid');
  var sentinelEl = document.getElementById('load-sentinel');
  var emptyStateEl = document.getElementById('empty-state');
  var searchInput = document.getElementById('search');
  var sortSelect = document.getElementById('sort-select');
  var randomBtn = document.getElementById('random-btn');
  var statsEl = document.getElementById('stats-bar');
  var filtersEl = document.getElementById('filters');
  var filterToggle = document.getElementById('filter-toggle');
  var filterCountEl = document.getElementById('filter-count');
  var colorGridWrap = document.getElementById('color-grid-wrap');
  var simBanner = document.getElementById('similarity-banner');
  var simSwatch = document.getElementById('similarity-swatch');
  var simLabel = document.getElementById('similarity-label');

  var lb = document.getElementById('lightbox');
  var lbImgWrap = lb.querySelector('.lb-img-wrap');
  var lbClose = lb.querySelector('.lb-close');
  var lbImg = document.getElementById('lb-img');
  var lbTitle = document.getElementById('lb-title');
  var lbDate = document.getElementById('lb-date');
  var lbTags = document.getElementById('lb-tags');
  var lbDl = document.getElementById('lb-download');
  var lbPalette = document.getElementById('lb-palette');

  var catalog = [];
  var titleTexts = [];
  var searchTexts = null;
  var linkedSlug = null;
  var lastFocus = null;
  var slugToIdx = new Map();
  var browseIndex = null;
  var visibleIndices = [];
  var renderedCount = 0;
  var currentLbPos = -1;
  var similarityMode = null;
  var shuffleSeedOrder = null;
  var debounceTimer = null;
  var baseStatsText = '';

  // Multi-dimensional filter state: AND across dimensions, OR within
  var activeFilters = {
    subject: {},
    mood: {},
    season: {},
    tod: {},
    country: {},
    market: {},
    color_bucket: {}
  };

  function thumbUrl(bingUrl) {
    return bingUrl.replace(THUMB_RE, '_400x240.jpg');
  }

  function fold(s) {
    return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .replace(/\u00f8/g, 'o').replace(/\u0142/g, 'l').replace(/\u00df/g, 'ss').replace(/\u00e6/g, 'ae');
  }

  function getJson(url) {
    // Revalidate so the index files always come from the same build (browse.json refers to catalog positions).
    return fetch(url, { cache: 'no-cache' }).then(function(r) {
      if (!r.ok) throw new Error(url + ' ' + r.status);
      return r.json();
    });
  }

  function dateLabel(rec) {
    if (!rec.r) return rec.d || '';
    return rec.d + ' \u00b7 ' + rec.r.map(function(m) { return marketLabels[m] || m; }).join(', ');
  }

  function hasActiveFilters() {
    return DIMS.some(function(d) { return Object.keys(activeFilters[d]).length > 0; });
  }

  // ── Filter panel chrome ────────────────────────────────────────────────

  var clearBtn = document.createElement('button');
  clearBtn.className = 'filter-clear';
  clearBtn.type = 'button';
  clearBtn.textContent = 'Clear filters';
  filtersEl.appendChild(clearBtn);

  filterToggle.addEventListener('click', function() {
    var open = filtersEl.classList.toggle('open');
    filterToggle.classList.toggle('open', open);
    filterToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
  });

  function updateClearBtn() {
    var total = DIMS.reduce(function(sum, c) {
      return sum + Object.keys(activeFilters[c]).length;
    }, 0);
    clearBtn.classList.toggle('show', total > 0);
    filterToggle.classList.toggle('has-active', total > 0);
    if (filterCountEl) filterCountEl.textContent = total > 0 ? total : '';
  }

  function syncFilterControlClasses() {
    filtersEl.querySelectorAll('.filter-pill').forEach(function(b) {
      var cat = b.getAttribute('data-category');
      var val = b.getAttribute('data-value');
      b.classList.toggle('active', Boolean(activeFilters[cat] && activeFilters[cat][val]));
    });
    colorGridWrap.querySelectorAll('.color-cell').forEach(function(b) {
      var val = b.getAttribute('data-color-bucket');
      b.classList.toggle('active', Boolean(activeFilters.color_bucket[val]));
    });
    document.querySelectorAll('.geo-option').forEach(function(b) {
      var val = b.getAttribute('data-country');
      b.classList.toggle('active', Boolean(activeFilters.country[val]));
    });
    var geoTrigger = document.querySelector('.geo-trigger');
    if (geoTrigger) {
      var cnt = Object.keys(activeFilters.country).length;
      geoTrigger.textContent = cnt ? 'Location (' + cnt + ') \u25BE' : 'Location \u25BE';
      geoTrigger.classList.toggle('active', cnt > 0);
    }
    updateClearBtn();
  }

  function resetAll(includeSearch) {
    DIMS.forEach(function(c) { activeFilters[c] = {}; });
    if (includeSearch) searchInput.value = '';
    similarityMode = null;
    simBanner.classList.remove('show');
    syncFilterControlClasses();
    applyFilters();
  }

  clearBtn.addEventListener('click', function() { resetAll(false); });
  document.getElementById('empty-reset').addEventListener('click', function() { resetAll(true); });

  // ── URL state sync ─────────────────────────────────────────────────────

  function syncUrl() {
    var params = new URLSearchParams();
    if (!similarityMode) {
      var q = (searchInput.value || '').trim();
      if (q) params.set('q', q);
      if (sortSelect.value && sortSelect.value !== 'newest') params.set('sort', sortSelect.value);
      DIMS.forEach(function(dim) {
        var keys = Object.keys(activeFilters[dim]);
        if (keys.length) params.set(dim, keys.join(','));
      });
    }
    if (currentLbPos >= 0 && visibleIndices[currentLbPos] !== undefined) {
      params.set('img', catalog[visibleIndices[currentLbPos]].s);
    }
    var qs = params.toString();
    var nextUrl = location.pathname + (qs ? '?' + qs : '');
    if (nextUrl !== location.pathname + location.search) {
      history.replaceState(null, '', nextUrl);
    }
  }

  function initFromUrl() {
    var params = new URLSearchParams(location.search);
    var q = params.get('q');
    if (q) searchInput.value = q;
    var sort = params.get('sort');
    if (sort === 'oldest' || sort === 'shuffle') sortSelect.value = sort;
    DIMS.forEach(function(dim) {
      var raw = params.get(dim);
      if (!raw) return;
      raw.split(',').forEach(function(val) {
        if (browseIndex[dim] && browseIndex[dim][val]) activeFilters[dim][val] = true;
      });
    });
    syncFilterControlClasses();
    applyFilters(false);

    var imgSlug = params.get('img');
    if (!slugToIdx.has(imgSlug)) return;
    var pos = visibleIndices.indexOf(slugToIdx.get(imgSlug));
    if (pos >= 0) openLightbox(pos);
    else if (q) linkedSlug = imgSlug;
    else openOutsideResults(imgSlug);
  }

  function openOutsideResults(slug) {
    resetAll(true);
    openLightbox(visibleIndices.indexOf(slugToIdx.get(slug)));
  }

  function onSearchReady() {
    var openIdx = currentLbPos >= 0 ? visibleIndices[currentLbPos] : null;
    if ((searchInput.value || '').trim() && !similarityMode) {
      applyFilters(false);
      if (openIdx !== null) currentLbPos = Math.max(0, visibleIndices.indexOf(openIdx));
    }
    if (linkedSlug && openIdx === null) {
      var pos = visibleIndices.indexOf(slugToIdx.get(linkedSlug));
      if (pos >= 0) openLightbox(pos);
      else openOutsideResults(linkedSlug);
    }
    linkedSlug = null;
  }

  // ── Stats ──────────────────────────────────────────────────────────────

  function computeBaseStats(b) {
    var parts = [catalog.length.toLocaleString() + ' photos'];
    if (b && b.country_counts) {
      parts.push(Object.keys(b.country_counts).length + ' countries');
    }
    if (b && b.season_counts) {
      var seaEntries = Object.keys(b.season_counts).map(function(k) { return [k, b.season_counts[k]]; });
      seaEntries.sort(function(x, y) { return y[1] - x[1]; });
      if (seaEntries[0]) parts.push('mostly ' + seaEntries[0][0]);
    }
    if (b && b.mood_counts) {
      var moodEntries = Object.keys(b.mood_counts).map(function(k) { return [k, b.mood_counts[k]]; });
      moodEntries.sort(function(x, y) { return y[1] - x[1]; });
      var topMoods = moodEntries.slice(0, 2).map(function(e) { return e[0]; });
      if (topMoods.length) parts.push(topMoods.join(', '));
    }
    baseStatsText = parts.join(' \u00b7 ');
  }

  function updateStatsBar() {
    if (!statsEl) return;
    if (similarityMode) {
      statsEl.textContent = 'Showing ' + visibleIndices.length + ' similar photos';
      return;
    }
    var q = (searchInput.value || '').trim();
    if (q || hasActiveFilters()) {
      statsEl.textContent = 'Showing ' + visibleIndices.length.toLocaleString() + ' of ' + catalog.length.toLocaleString() + ' photos';
    } else {
      statsEl.textContent = baseStatsText;
    }
  }

  // ── Lazy card rendering ────────────────────────────────────────────────

  function createCardElement(rec, posInVisible) {
    var card = document.createElement('div');
    card.className = 'card';

    var a = document.createElement('a');
    a.href = rec.u;
    a.setAttribute('data-slug', rec.s);
    a.addEventListener('click', function(e) {
      e.preventDefault();
      openLightbox(posInVisible);
    });

    var img = document.createElement('img');
    img.src = thumbUrl(rec.u);
    img.alt = rec.t || rec.s;
    img.loading = 'lazy';
    img.decoding = 'async';
    img.onerror = function() { card.style.display = 'none'; };
    a.appendChild(img);

    if (rec.cp && rec.cp.length) {
      var strip = document.createElement('div');
      strip.className = 'card-colors';
      rec.cp.slice(0, 5).forEach(function(c) {
        var sw = document.createElement('span');
        sw.className = 'card-color';
        sw.style.background = c.hex;
        sw.style.flex = String(c.w);
        sw.title = c.name || '';
        strip.appendChild(sw);
      });
      a.appendChild(strip);
    }

    var titleSpan = document.createElement('span');
    titleSpan.className = 'card-title';
    titleSpan.textContent = rec.t || rec.s;
    a.appendChild(titleSpan);

    var dateSpan = document.createElement('span');
    dateSpan.className = 'card-date';
    dateSpan.textContent = rec.r && rec.r.length > 3 ? rec.d + ' \u00b7 ' + rec.r.length + ' regions' : dateLabel(rec);
    a.appendChild(dateSpan);

    card.appendChild(a);
    return card;
  }

  function renderNextBatch() {
    if (renderedCount >= visibleIndices.length) return;
    var end = Math.min(renderedCount + BATCH_SIZE, visibleIndices.length);
    var frag = document.createDocumentFragment();
    for (var pos = renderedCount; pos < end; pos++) {
      frag.appendChild(createCardElement(catalog[visibleIndices[pos]], pos));
    }
    gridEl.appendChild(frag);
    renderedCount = end;
    // The observer only fires on changes, so re-arm it in case the sentinel is still in view.
    if (observer) {
      observer.unobserve(sentinelEl);
      observer.observe(sentinelEl);
    }
  }

  function renderVisibleGrid() {
    gridEl.innerHTML = '';
    renderedCount = 0;
    emptyStateEl.hidden = visibleIndices.length > 0;
    randomBtn.disabled = visibleIndices.length === 0;
    updateStatsBar();
    renderNextBatch();
  }

  var observer = null;
  if ('IntersectionObserver' in window) {
    observer = new IntersectionObserver(function(entries) {
      if (entries.some(function(e) { return e.isIntersecting; })) {
        renderNextBatch();
      }
    }, { rootMargin: '600px' });
    observer.observe(sentinelEl);
  }

  // ── Filter controls builders ───────────────────────────────────────────

  function buildFilterGroup(label, items, category, stateObj) {
    if (!items || !items.length) return;
    var group = document.createElement('div');
    group.className = 'filter-group';
    var lbl = document.createElement('span');
    lbl.className = 'filter-label';
    lbl.textContent = label;
    group.appendChild(lbl);
    items.forEach(function(item) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'filter-pill';
      btn.textContent = item.label;
      btn.setAttribute('data-category', category);
      btn.setAttribute('data-value', item.value);
      if (stateObj[item.value]) btn.classList.add('active');
      btn.addEventListener('click', function() {
        if (stateObj[item.value]) { delete stateObj[item.value]; btn.classList.remove('active'); }
        else { stateObj[item.value] = true; btn.classList.add('active'); }
        updateClearBtn();
        applyFilters();
      });
      group.appendChild(btn);
    });
    filtersEl.insertBefore(group, clearBtn);
  }

  function buildAllFilters(b) {
    var sc = b.subject_counts || {};
    var subjItems = subjectOrder.filter(function(s) { return sc[s]; }).map(function(s) {
      return { value: s, label: (subjectLabels[s] || s) + ' (' + sc[s] + ')' };
    });
    buildFilterGroup('Subject', subjItems, 'subject', activeFilters.subject);

    if (b.mood_counts) {
      var moodItems = Object.keys(b.mood_counts).map(function(k) { return [k, b.mood_counts[k]]; });
      moodItems.sort(function(a, c) { return c[1] - a[1]; });
      buildFilterGroup('Mood', moodItems.map(function(e) {
        return { value: e[0], label: e[0] + ' (' + e[1] + ')' };
      }), 'mood', activeFilters.mood);
    }

    if (b.season_counts) {
      var seaItems = seasonOrder.filter(function(s) { return b.season_counts[s]; }).map(function(s) {
        return { value: s, label: s + ' (' + b.season_counts[s] + ')' };
      });
      buildFilterGroup('Season', seaItems, 'season', activeFilters.season);
    }

    if (b.tod_counts) {
      var todItems = todOrder.filter(function(s) { return b.tod_counts[s]; }).map(function(s) {
        return { value: s, label: s + ' (' + b.tod_counts[s] + ')' };
      });
      buildFilterGroup('Time of day', todItems, 'tod', activeFilters.tod);
    }

    if (b.market_counts && Object.keys(b.market_counts).length > 1) {
      var marketItems = Object.keys(marketLabels).filter(function(m) { return b.market_counts[m]; }).map(function(m) {
        return { value: m, label: marketLabels[m] + ' (' + b.market_counts[m] + ')' };
      });
      buildFilterGroup('Shown in', marketItems, 'market', activeFilters.market);
    }

    buildGeoDropdown(b);
  }

  function buildColorGrid(b) {
    if (!b.color_bucket || !b.color_bucket_hex) return;
    var bucketToIdxs = b.color_bucket;
    var bucketToHex = b.color_bucket_hex;
    var bucketOrder = b.color_bucket_order || Object.keys(bucketToIdxs);
    var grid = document.createElement('div');
    grid.className = 'color-grid';
    bucketOrder.forEach(function(label) {
      if (!bucketToIdxs[label]) return;
      var hex = bucketToHex[label];
      var count = bucketToIdxs[label].length;
      var cell = document.createElement('button');
      cell.type = 'button';
      cell.className = 'color-cell';
      cell.style.background = hex;
      cell.title = label + ' (' + count + ')';
      cell.setAttribute('aria-label', label + ' (' + count + ')');
      cell.setAttribute('data-color-bucket', label);
      cell.addEventListener('click', function() {
        if (activeFilters.color_bucket[label]) {
          delete activeFilters.color_bucket[label];
          cell.classList.remove('active');
        } else {
          activeFilters.color_bucket[label] = true;
          cell.classList.add('active');
        }
        updateClearBtn();
        applyFilters();
      });
      grid.appendChild(cell);
    });
    colorGridWrap.appendChild(grid);
  }

  function buildGeoDropdown(b) {
    if (!b.country_counts) return;
    var countryToRegion = b.country_to_region || {};
    var countries = Object.keys(b.country_counts).map(function(k) {
      return { name: k, count: b.country_counts[k], region: countryToRegion[k] || 'Other' };
    });
    var regionMap = {};
    countries.forEach(function(c) {
      if (!regionMap[c.region]) regionMap[c.region] = [];
      regionMap[c.region].push(c);
    });
    Object.keys(regionMap).forEach(function(r) {
      regionMap[r].sort(function(a, c) { return c.count - a.count; });
    });
    var regionOrder = Object.keys(regionMap).sort(function(a, c) {
      var ta = regionMap[a].reduce(function(s, x) { return s + x.count; }, 0);
      var tc = regionMap[c].reduce(function(s, x) { return s + x.count; }, 0);
      return tc - ta;
    });

    var group = document.createElement('div');
    group.className = 'filter-group';
    var lbl = document.createElement('span');
    lbl.className = 'filter-label';
    lbl.textContent = 'Location';
    group.appendChild(lbl);

    var ddWrap = document.createElement('div');
    ddWrap.className = 'geo-dropdown-wrap';
    var trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'geo-trigger';
    trigger.textContent = 'Location \u25BE';
    ddWrap.appendChild(trigger);

    var dd = document.createElement('div');
    dd.className = 'geo-dropdown';
    var geoSearch = document.createElement('input');
    geoSearch.className = 'geo-search';
    geoSearch.placeholder = 'Search countries\u2026';
    dd.appendChild(geoSearch);

    var listEl = document.createElement('div');
    regionOrder.forEach(function(region) {
      var header = document.createElement('div');
      header.className = 'geo-region-header';
      header.textContent = region;
      header.setAttribute('data-region', region);
      listEl.appendChild(header);
      regionMap[region].forEach(function(c) {
        var opt = document.createElement('button');
        opt.type = 'button';
        opt.className = 'geo-option';
        opt.setAttribute('data-country', c.name);
        opt.setAttribute('data-region', region);
        var nameSpan = document.createElement('span');
        nameSpan.textContent = c.name;
        var countSpan = document.createElement('span');
        countSpan.className = 'geo-count';
        countSpan.textContent = c.count;
        opt.appendChild(nameSpan);
        opt.appendChild(countSpan);
        opt.addEventListener('click', function() {
          if (activeFilters.country[c.name]) {
            delete activeFilters.country[c.name];
            opt.classList.remove('active');
          } else {
            activeFilters.country[c.name] = true;
            opt.classList.add('active');
          }
          var cnt = Object.keys(activeFilters.country).length;
          trigger.textContent = cnt ? 'Location (' + cnt + ') \u25BE' : 'Location \u25BE';
          trigger.classList.toggle('active', cnt > 0);
          updateClearBtn();
          applyFilters();
        });
        listEl.appendChild(opt);
      });
    });
    dd.appendChild(listEl);
    ddWrap.appendChild(dd);
    group.appendChild(ddWrap);
    filtersEl.insertBefore(group, clearBtn);

    trigger.addEventListener('click', function(e) {
      e.stopPropagation();
      dd.classList.toggle('open');
    });
    document.addEventListener('click', function(e) {
      if (!ddWrap.contains(e.target)) dd.classList.remove('open');
    });
    ddWrap.addEventListener('keydown', function(e) {
      if (e.key !== 'Escape') return;
      dd.classList.remove('open');
      trigger.focus();
    });
    geoSearch.addEventListener('input', function() {
      var q = fold(geoSearch.value);
      var visibleRegions = {};
      listEl.querySelectorAll('.geo-option').forEach(function(opt) {
        var name = fold(opt.getAttribute('data-country'));
        var show = !q || name.indexOf(q) >= 0;
        opt.style.display = show ? '' : 'none';
        if (show) visibleRegions[opt.getAttribute('data-region')] = true;
      });
      listEl.querySelectorAll('.geo-region-header').forEach(function(h) {
        h.style.display = visibleRegions[h.getAttribute('data-region')] ? '' : 'none';
      });
    });
  }

  // ── Filtering & sorting ────────────────────────────────────────────────

  function getBaseOrder() {
    var mode = sortSelect.value;
    if (mode === 'oldest') {
      var rev = new Array(catalog.length);
      for (var i = 0; i < catalog.length; i++) rev[i] = catalog.length - 1 - i;
      return rev;
    }
    if (mode === 'shuffle') {
      if (!shuffleSeedOrder || shuffleSeedOrder.length !== catalog.length) {
        shuffleSeedOrder = new Array(catalog.length);
        for (var j = 0; j < catalog.length; j++) shuffleSeedOrder[j] = j;
        for (var k = shuffleSeedOrder.length - 1; k > 0; k--) {
          var r = Math.floor(Math.random() * (k + 1));
          var tmp = shuffleSeedOrder[k];
          shuffleSeedOrder[k] = shuffleSeedOrder[r];
          shuffleSeedOrder[r] = tmp;
        }
      }
      return shuffleSeedOrder;
    }
    var asc = new Array(catalog.length);
    for (var n = 0; n < catalog.length; n++) asc[n] = n;
    return asc;
  }

  // Match whole words; fall back to word beginnings when a term matches nothing (e.g. half-typed words).
  function termRegex(term, texts) {
    var prefix = '(?:^|[^a-z0-9])' + term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    var whole = new RegExp(prefix + '(?![a-z0-9])');
    return texts.some(function(t) { return whole.test(t); }) ? whole : new RegExp(prefix);
  }

  function applyFilters(shouldSyncUrl) {
    similarityMode = null;
    simBanner.classList.remove('show');

    var q = fold((searchInput.value || '').trim());
    var texts = searchTexts || titleTexts;
    var regexes = (q ? q.split(/\s+/) : []).map(function(t) { return termRegex(t, texts); });

    // Build an integer index Set for each active dimension (OR within, AND across)
    var dimSets = [];
    if (browseIndex) {
      DIMS.forEach(function(dim) {
        var keys = Object.keys(activeFilters[dim]);
        var idxMap = browseIndex[dim];
        if (!keys.length || !idxMap) return;
        var set = new Set();
        keys.forEach(function(k) {
          var arr = idxMap[k];
          if (!arr) return;
          for (var i = 0; i < arr.length; i++) set.add(arr[i]);
        });
        dimSets.push(set);
      });
    }

    var order = getBaseOrder();
    visibleIndices = [];
    for (var i = 0; i < order.length; i++) {
      var idx = order[i];
      var ok = true;
      for (var d = 0; d < dimSets.length; d++) {
        if (!dimSets[d].has(idx)) { ok = false; break; }
      }
      if (!ok) continue;
      if (regexes.length > 0) {
        for (var r = 0; r < regexes.length; r++) {
          if (!regexes[r].test(texts[idx])) { ok = false; break; }
        }
      }
      if (ok) visibleIndices.push(idx);
    }

    renderVisibleGrid();
    if (shouldSyncUrl !== false) syncUrl();
  }

  // ── Lightbox ───────────────────────────────────────────────────────────

  function preloadAdjacent(pos) {
    if (visibleIndices.length <= 1) return;
    [-1, 1].forEach(function(delta) {
      var adjPos = (pos + delta + visibleIndices.length) % visibleIndices.length;
      var rec = catalog[visibleIndices[adjPos]];
      if (rec && rec.u) {
        var pre = new Image();
        pre.src = rec.u;
      }
    });
  }

  function addLightboxTag(label, dim, value) {
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lb-tag';
    btn.textContent = label;
    btn.addEventListener('click', function(e) {
      e.stopPropagation();
      closeLightbox();
      DIMS.forEach(function(d) { activeFilters[d] = {}; });
      activeFilters[dim][value] = true;
      syncFilterControlClasses();
      applyFilters();
    });
    lbTags.appendChild(btn);
  }

  function openLightbox(pos) {
    if (pos < 0 || pos >= visibleIndices.length) return;
    var rec = catalog[visibleIndices[pos]];
    if (!rec) return;

    currentLbPos = pos;
    lbImgWrap.classList.add('loading');
    lbImg.onload = function() { lbImgWrap.classList.remove('loading'); };
    lbImg.onerror = function() { lbImgWrap.classList.remove('loading'); };
    lbImg.src = rec.u;
    lbImg.alt = rec.t || rec.s;
    lbTitle.textContent = rec.t || rec.s;
    lbDate.textContent = dateLabel(rec);
    lbDl.textContent = '\u2193 Download' + (/_UHD\./.test(rec.u) ? ' UHD' : '');
    lbDl.href = rec.u;

    lbTags.innerHTML = '';
    if (rec.co) addLightboxTag(rec.co, 'country', rec.co);
    if (rec.sub && rec.sub.length) {
      rec.sub.forEach(function(s) { addLightboxTag(subjectLabels[s] || s, 'subject', s); });
    }
    if (rec.mood) addLightboxTag(rec.mood, 'mood', rec.mood);
    if (rec.sea) addLightboxTag(rec.sea, 'season', rec.sea);
    if (rec.tod) addLightboxTag(rec.tod, 'tod', rec.tod);

    lbPalette.innerHTML = '';
    if (rec.cp && rec.cp.length) {
      rec.cp.forEach(function(c) {
        var sw = document.createElement('button');
        sw.type = 'button';
        sw.className = 'lb-palette-swatch';
        sw.setAttribute('aria-label', 'Find photos similar in color to ' + c.name);
        sw.style.background = c.hex;
        sw.title = c.name + ' (' + Math.round(c.w * 100) + '%)';
        sw.addEventListener('click', function(e) {
          e.stopPropagation();
          closeLightbox();
          showSimilar(c.hex, c.name);
        });
        lbPalette.appendChild(sw);
      });
    }

    if (!lb.classList.contains('show')) {
      lastFocus = document.activeElement;
      setBackgroundInert(true);
      lb.classList.add('show');
      lbClose.focus();
    }
    document.body.style.overflow = 'hidden';
    preloadAdjacent(pos);
    syncUrl();
  }

  function setBackgroundInert(inert) {
    Array.from(document.body.children).forEach(function(el) {
      if (el !== lb) el.inert = inert;
    });
  }

  function closeLightbox() {
    lb.classList.remove('show');
    setBackgroundInert(false);
    if (lastFocus) lastFocus.focus({ preventScroll: true });
    lbImgWrap.classList.remove('loading');
    lbImg.src = '';
    document.body.style.overflow = '';
    currentLbPos = -1;
    syncUrl();
  }

  function navigateLightbox(delta) {
    if (currentLbPos < 0 || !visibleIndices.length) return;
    openLightbox((currentLbPos + delta + visibleIndices.length) % visibleIndices.length);
  }

  function openRandomWallpaper() {
    if (!visibleIndices.length) return;
    var pos = Math.floor(Math.random() * visibleIndices.length);
    if (visibleIndices.length > 1 && pos === currentLbPos) {
      pos = (pos + 1) % visibleIndices.length;
    }
    openLightbox(pos);
  }

  // The photos are on another domain, where browsers ignore the link's download attribute.
  lbDl.addEventListener('click', function(e) {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    if (lbDl.classList.contains('busy')) return;
    var rec = catalog[visibleIndices[currentLbPos]];
    var label = lbDl.textContent;
    lbDl.classList.add('busy');
    lbDl.textContent = 'Downloading\u2026';
    fetch(rec.u).then(function(r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.blob();
    }).then(function(blob) {
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = rec.s + '.jpg';
      a.click();
      setTimeout(function() { URL.revokeObjectURL(url); }, 60000);
    }).catch(function() {
      window.open(rec.u, '_blank');
    }).then(function() {
      lbDl.classList.remove('busy');
      lbDl.textContent = label;
    });
  });

  lbClose.addEventListener('click', closeLightbox);
  document.getElementById('lb-prev').addEventListener('click', function(e) { e.stopPropagation(); navigateLightbox(-1); });
  document.getElementById('lb-next').addEventListener('click', function(e) { e.stopPropagation(); navigateLightbox(1); });
  document.getElementById('lb-random').addEventListener('click', function(e) { e.stopPropagation(); openRandomWallpaper(); });
  randomBtn.addEventListener('click', openRandomWallpaper);
  lb.addEventListener('click', function(e) { if (e.target === lb) closeLightbox(); });

  document.addEventListener('keydown', function(e) {
    if (!lb.classList.contains('show')) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === 'Escape') closeLightbox();
    else if (e.key === 'ArrowLeft') navigateLightbox(-1);
    else if (e.key === 'ArrowRight') navigateLightbox(1);
    else if (e.key === 'r' || e.key === 'R') openRandomWallpaper();
  });

  // Touch swipe navigation on mobile lightbox
  var touchStartX = null;
  var touchStartY = null;
  lb.addEventListener('touchstart', function(e) {
    if (!e.touches || e.touches.length !== 1) return;
    touchStartX = e.touches[0].clientX;
    touchStartY = e.touches[0].clientY;
  }, { passive: true });
  lb.addEventListener('touchend', function(e) {
    if (touchStartX === null || !e.changedTouches || !e.changedTouches.length) return;
    var dx = e.changedTouches[0].clientX - touchStartX;
    var dy = e.changedTouches[0].clientY - touchStartY;
    touchStartX = null;
    touchStartY = null;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) {
      navigateLightbox(dx < 0 ? 1 : -1);
    }
  }, { passive: true });

  // ── Color similarity ───────────────────────────────────────────────────

  function hexToRgb(hex) {
    return [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)];
  }
  function rgbDist(a, b) {
    return Math.sqrt((a[0] - b[0]) * (a[0] - b[0]) + (a[1] - b[1]) * (a[1] - b[1]) + (a[2] - b[2]) * (a[2] - b[2]));
  }
  var MAX_RGB_DIST = Math.sqrt(3 * 255 * 255);
  function similarityScore(qRgb, palette) {
    var score = 0;
    for (var i = 0; i < palette.length; i++) {
      var d = rgbDist(qRgb, hexToRgb(palette[i].hex));
      score += palette[i].w * Math.max(0, 1 - d / MAX_RGB_DIST);
    }
    return score;
  }

  function showSimilar(queryHex, colorName) {
    var qRgb = hexToRgb(queryHex);
    var scored = [];
    for (var i = 0; i < catalog.length; i++) {
      var cp = catalog[i].cp;
      if (!cp || !cp.length) continue;
      scored.push([i, similarityScore(qRgb, cp)]);
    }
    scored.sort(function(a, b) { return b[1] - a[1]; });
    visibleIndices = scored.slice(0, 60).map(function(p) { return p[0]; });
    similarityMode = { hex: queryHex, name: colorName };
    simSwatch.style.background = queryHex;
    simLabel.textContent = 'Showing images similar in color to ' + colorName;
    simBanner.classList.add('show');
    renderVisibleGrid();
    syncUrl();
  }

  document.getElementById('similarity-clear').addEventListener('click', function() {
    applyFilters();
  });

  // ── Input listeners & bootstrap ────────────────────────────────────────

  searchInput.addEventListener('input', function() {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(function() { applyFilters(); }, 180);
  });

  sortSelect.addEventListener('change', function() {
    if (sortSelect.value === 'shuffle') shuffleSeedOrder = null;
    applyFilters();
  });

  Promise.all([
    getJson('catalog.json'),
    getJson('browse.json')
  ]).then(function(results) {
    catalog = results[0];
    browseIndex = results[1];
    catalog.forEach(function(rec, idx) {
      slugToIdx.set(rec.s, idx);
      titleTexts.push(fold([rec.t, rec.tl, rec.d, rec.co, (rec.sub || []).join(' '), rec.mood, rec.sea].join(' ')));
    });
    searchInput.disabled = false;
    searchInput.placeholder = 'Refine by keyword\u2026';
    computeBaseStats(browseIndex);
    buildColorGrid(browseIndex);
    buildAllFilters(browseIndex);
    initFromUrl();

    // Lazy-load full-text search index in the background without blocking first paint
    getJson('search.json')
      .then(function(texts) {
        if (texts.length !== catalog.length) return;
        searchTexts = texts.map(function(t, idx) { return fold(t + ' ' + catalog[idx].d); });
      })
      .catch(function() {})
      .then(onSearchReady);
  }).catch(function() {
    searchInput.placeholder = 'Failed to load gallery data';
  });
})();
