/* FotoPick — interakcje */
(function () {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const csrf = () => ($('meta[name=csrf-token]') || {}).content || '';
  const apiBase = document.body.dataset.api || '/api/zdjecie/0/';
  const apiUrl = (id, suffix = '') => apiBase.replace(/\/0\/$/, `/${id}/`) + suffix;

  // --- powiadomienie -------------------------------------------------------
  let toastTimer;
  function toast(message, isError) {
    const el = $('#toast');
    if (!el) return;
    // okna dialogowe leżą w górnej warstwie — komunikat musi trafić do otwartego okna
    const host = $$('dialog[open]').pop() || document.body;
    if (el.parentNode !== host) host.append(el);
    el.textContent = message;
    el.classList.toggle('error', !!isError);
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 1800);
  }

  // --- pozycja przewinięcia po akcjach masowych ----------------------------
  // formularz wraca na tę samą stronę; zapamiętaj, gdzie był użytkownik
  const SCROLL_KEY = 'fotopick-scroll';
  const here = () => location.pathname + location.search;
  function saveScroll() {
    try {
      sessionStorage.setItem(SCROLL_KEY, JSON.stringify({ p: here(), y: window.scrollY, t: Date.now() }));
    } catch (e) { /* brak sessionStorage */ }
  }
  try {
    const saved = JSON.parse(sessionStorage.getItem(SCROLL_KEY) || 'null');
    sessionStorage.removeItem(SCROLL_KEY);
    if (saved && saved.p === here() && Date.now() - saved.t < 15000) {
      window.scrollTo(0, saved.y);
    }
  } catch (e) { /* brak sessionStorage */ }

  async function updatePhoto(id, payload) {
    const resp = await fetch(apiUrl(id, 'zmien/'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      body: JSON.stringify(payload),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      toast(data.error || 'Nie udało się zapisać', true);
      throw new Error(data.error || resp.status);
    }
    return data;
  }

  const catalogEl = $('#picker-catalog');
  const catalog = catalogEl ? JSON.parse(catalogEl.textContent) : { persons: [], albums: [], printsets: [] };

  function addToCatalog(kind, item) {
    if (!item || catalog[kind].some(x => x.id === item.id)) return;
    catalog[kind].push(item);
    const key = x => (x.path || x.name).toLowerCase();
    catalog[kind].sort((a, b) => key(a).localeCompare(key(b), 'pl'));
  }

  // --- okna dialogowe -----------------------------------------------------
  document.addEventListener('click', e => {
    const opener = e.target.closest('[data-open]');
    if (opener) {
      const dlg = document.getElementById(opener.dataset.open);
      if (dlg) { dlg.showModal(); const f = $('[autofocus]', dlg); if (f) f.focus(); }
    }
    const closer = e.target.closest('[data-close]');
    if (closer) closer.closest('dialog').close();
  });
  $$('dialog.modal').forEach(dlg => {
    // klik w tło zamyka okno
    dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
    if (dlg.hasAttribute('data-autoopen')) dlg.showModal();
  });

  // --- własne okno potwierdzenia (zamiast confirm() przeglądarki) -----------
  function askConfirm({ title = 'Na pewno?', text = '', ok = 'Usuń', safe = false } = {}) {
    const dlg = $('#confirm');
    if (!dlg) return Promise.resolve(window.confirm(title));
    $('[data-confirm-title]', dlg).textContent = title;
    const textEl = $('[data-confirm-text]', dlg);
    textEl.textContent = text;
    textEl.hidden = !text;
    const okBtn = $('[data-confirm-ok]', dlg);
    okBtn.textContent = ok;
    okBtn.className = safe ? 'primary' : 'danger solid';
    dlg.classList.toggle('safe', safe);
    return new Promise(resolve => {
      let result = false;
      const finish = value => { result = value; dlg.close(); };
      okBtn.onclick = () => finish(true);
      $('[data-confirm-cancel]', dlg).onclick = () => finish(false);
      dlg.onclick = e => { if (e.target === dlg) finish(false); };
      dlg.addEventListener('close', () => resolve(result), { once: true });
      dlg.showModal();
      okBtn.focus();
    });
  }

  document.addEventListener('submit', e => {
    const form = e.target;
    if (!form.dataset || form.dataset.confirm === undefined || form.dataset.confirmed) return;
    e.preventDefault();
    askConfirm({
      title: form.dataset.confirmTitle || 'Na pewno?',
      text: form.dataset.confirm,
      ok: form.dataset.confirmOk || 'Usuń',
      safe: form.dataset.confirmSafe !== undefined,
    }).then(ok => {
      if (!ok) return;
      form.dataset.confirmed = '1';
      form.submit();
    });
  });

  // --- menu „⋯” ------------------------------------------------------------
  const closeMenus = except => $$('.dots-list').forEach(list => { if (list !== except) list.hidden = true; });
  document.addEventListener('click', e => {
    const btn = e.target.closest('.dots-btn');
    if (btn) {
      e.preventDefault();
      const list = btn.nextElementSibling;
      closeMenus(list);
      list.hidden = !list.hidden;
      return;
    }
    if (e.target.closest('.dots-list button')) { closeMenus(); return; }
    if (!e.target.closest('.dots-list')) closeMenus();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeMenus(); });

  // --- przeglądanie folderów: wybór miejsca albumu ------------------------
  const albumById = id => catalog.albums.find(a => String(a.id) === String(id));
  const albumKids = id => catalog.albums
    .filter(a => String(a.parent == null ? '' : a.parent) === String(id || ''))
    .sort((a, b) => a.name.localeCompare(b.name, 'pl'));
  const albumPath = id => { const a = albumById(id); return a ? (a.path || a.name) : ''; };
  // album razem ze wszystkimi folderami w środku
  function albumSubtree(id) {
    const out = new Set();
    if (!id) return out;
    const stack = [String(id)];
    while (stack.length) {
      const cur = stack.pop();
      if (out.has(cur)) continue;
      out.add(cur);
      albumKids(cur).forEach(k => stack.push(String(k.id)));
    }
    return out;
  }

  const FOLDER_SVG = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
  const CHEV_SVG = '<svg class="chev" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>';
  const albumParent = id => { const a = albumById(id); return a && a.parent != null ? String(a.parent) : ''; };
  // ścieżka: Poziom główny › A › B (klik przechodzi do danego miejsca)
  function drawCrumbs(box, here, go) {
    box.innerHTML = '';
    const chain = [];
    for (let a = albumById(here); a; a = a.parent != null ? albumById(a.parent) : null) chain.unshift(a);
    const crumb = (label, id, current) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'fb-crumb' + (current ? ' on' : '');
      b.textContent = label;
      b.addEventListener('click', () => go(String(id)));
      box.append(b);
    };
    crumb('Poziom główny', '', !chain.length);
    chain.forEach((a, i) => {
      const sep = document.createElement('span');
      sep.className = 'fb-sep';
      sep.textContent = '›';
      box.append(sep);
      crumb(a.name, a.id, i === chain.length - 1);
    });
  }
  const foldersLabel = n => (n ? `${n} ${plural(n, 'folder', 'foldery', 'folderów')}` : '');

  const FolderBrowser = (function () {
    const dlg = $('#folder-browser');
    if (!dlg) return null;
    const crumbs = $('.fb-crumbs', dlg);
    const list = $('.fb-list', dlg);
    const chooseBtn = $('[data-fb-choose]', dlg);
    const createWrap = $('.fb-create', dlg);
    const createBtn = $('.fb-create-btn', dlg);
    const createForm = $('.fb-create-form', dlg);
    const createName = $('input[name=name]', createForm);
    let here = '';
    let exclude = new Set();
    let o = {};

    function go(id) { here = String(id || ''); render(); }

    function render() {
      drawCrumbs(crumbs, here, go);
      list.innerHTML = '';
      const kids = albumKids(here);
      if (!kids.length) {
        const li = document.createElement('li');
        li.className = 'fb-empty';
        li.textContent = here ? 'Brak folderów w środku' : 'Brak albumów';
        list.append(li);
      }
      kids.forEach(a => {
        const li = document.createElement('li');
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'fb-item';
        const blocked = exclude.has(String(a.id));
        const marked = String(a.id) === String(o.self || '') || String(a.id) === String(o.current || '')
          || (o.selfMany || []).map(String).includes(String(a.id));
        btn.innerHTML = FOLDER_SVG + '<span class="fb-name"></span><span class="fb-meta"></span>' + (blocked ? '' : CHEV_SVG);
        $('.fb-name', btn).textContent = a.name;
        $('.fb-meta', btn).textContent = marked ? (o.selfMany ? 'zaznaczony' : 'ten album')
          : (o.meta ? o.meta(a) : foldersLabel(albumKids(a.id).length));
        if (blocked) {
          btn.disabled = true;
          btn.title = o.selfMany ? 'Albumów nie można umieścić w nich samych' : 'Albumu nie można umieścić w nim samym';
        } else {
          btn.title = 'Otwórz';
          btn.addEventListener('click', () => go(a.id));
        }
        li.append(btn);
        list.append(li);
      });
      const a = albumById(here);
      const rootBlocked = !here && o.allowRoot === false;
      const already = o.stayAt !== undefined && here === String(o.stayAt);
      chooseBtn.disabled = rootBlocked || already || (o.current && here === String(o.current))
        || (o.canChoose && a && !o.canChoose(a));
      chooseBtn.textContent = already ? ((o.selfMany || []).length > 1 ? 'Albumy już tu są' : 'Album już tu jest')
        : o.chooseLabel ? o.chooseLabel(a)
        : (a ? `Umieść w „${a.name}”` : 'Umieść na poziomie głównym');
      createForm.hidden = true;
      foot.hidden = false;
      createWrap.hidden = !o.onCreate;
      createBtn.hidden = false;
      const noun = o.createNoun || 'album';
      $('[data-fb-create-label]', createBtn).textContent = a ? `Nowy ${noun} w „${a.name}”` : `Nowy ${noun}`;
    }

    chooseBtn.addEventListener('click', () => {
      const value = here;
      dlg.close();
      if (o.onPick) o.onPick(value);
    });
    const foot = $('.fb-foot', dlg);
    createBtn.addEventListener('click', () => {
      createBtn.hidden = true;
      createForm.hidden = false;
      foot.hidden = true;                    // w trakcie tworzenia tylko jedno „Anuluj”
      createName.value = '';
      createName.placeholder = o.createNoun === 'folder' ? 'Nazwa folderu' : 'Nazwa albumu';
      createName.focus();
    });
    $('[data-fb-cancel-create]', dlg).addEventListener('click', () => { createForm.hidden = true; createBtn.hidden = false; foot.hidden = false; });
    createForm.addEventListener('submit', e => {
      e.preventDefault();
      const name = createName.value.trim();
      if (!name) return;
      const parent = here;
      dlg.close();
      o.onCreate(name, parent);
    });

    function open(opts) {
      o = opts;
      exclude = new Set();
      (o.selfMany || (o.self ? [o.self] : [])).forEach(id => albumSubtree(String(id)).forEach(x => exclude.add(x)));
      $('[data-fb-title]', dlg).textContent = o.title || 'Gdzie umieścić?';
      $('[data-fb-create-submit]', dlg).textContent = o.createSubmit || 'Utwórz';
      const start = o.value && albumById(o.value) && !exclude.has(String(o.value)) ? String(o.value) : '';
      go(start);
      dlg.showModal();
      if (!chooseBtn.disabled) chooseBtn.focus();
    }
    return { open };
  })();

  // pole „Folder nadrzędny”: ukryte pole + przycisk ze ścieżką, wybór w oknie folderów
  function folderFieldValue(field) { return $('input[name=parent]', field).value; }
  function setFolderField(field, value, self) {
    if (!field) return;
    if (self !== undefined) field.dataset.exclude = self || '';
    const v = value && albumById(value) ? String(value) : '';
    $('input[name=parent]', field).value = v;
    $('.folder-field-path', field).textContent = v ? albumPath(v) : 'Poziom główny';
  }
  $$('[data-folder-field]').forEach(field => setFolderField(field, folderFieldValue(field)));
  document.addEventListener('click', e => {
    const btn = e.target.closest('.folder-field-btn');
    if (!btn || !FolderBrowser) return;
    const field = btn.closest('[data-folder-field]');
    FolderBrowser.open({
      value: folderFieldValue(field),
      self: field.dataset.exclude,
      title: field.dataset.exclude ? 'Gdzie przenieść album?' : 'Gdzie umieścić album?',
      onPick: v => setFolderField(field, v),
    });
  });

  // --- okno wyboru: osoby / albumy / do wywołania --------------------------
  const LABELS = {
    persons: { title: 'Osoby', create: 'Nowa osoba', placeholder: 'Imię, np. Ania', empty: 'Brak osób' },
    albums: { title: 'Albumy', create: 'Nowy album', placeholder: 'Nazwa albumu', empty: 'Brak albumów' },
    printsets: { title: 'Do wywołania', create: 'Nowe do wywołania', placeholder: 'np. Wakacje 10x15', empty: 'Nic tu jeszcze nie ma' },
  };

  const Picker = (function () {
    const dlg = $('#picker');
    if (!dlg) return null;
    const title = $('[data-title]', dlg);
    const search = $('.picker-search', dlg);
    const list = $('.picker-list', dlg);
    const createBtn = $('.picker-create-btn', dlg);
    const createForm = $('.picker-create-form', dlg);
    const parentWrap = $('.picker-parent', dlg);
    const parentField = $('[data-folder-field]', parentWrap);
    const foot = $('.modal-foot', dlg);
    const nameInput = $('input[name=name]', createForm);
    const doneBtn = $('.modal-foot [data-close]', dlg);
    const tabsEl = $('.picker-tabs', dlg);
    const crumbsEl = $('.picker-crumbs', dlg);
    let albumHere = '';                       // bieżący folder przy przeglądaniu albumów
    const browsing = () => opts.kind === 'albums' && !search.value.trim();
    let opts = null;
    let selected = new Set();
    let confirmed = false;

    dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
    doneBtn.addEventListener('click', () => { confirmed = true; });
    dlg.addEventListener('close', () => { if (opts && opts.onClose) opts.onClose(selected, confirmed); });

    // zakładki (np. Osoby / Albumy / Do wywołania) – każda ma własny zbiór zaznaczonych
    function renderTabs() {
      tabsEl.hidden = !opts.tabs;
      if (!opts.tabs) return;
      tabsEl.innerHTML = '';
      opts.tabs.forEach(kind => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = kind === opts.kind ? 'on' : '';
        b.textContent = LABELS[kind].title;
        const n = opts.tabCount ? opts.tabCount(kind) : opts.selectedByKind[kind].size;
        if (n) {
          const c = document.createElement('span');
          c.className = 'tab-count';
          c.textContent = n;
          b.append(c);
        }
        b.addEventListener('click', () => { setKind(kind); render(); search.focus(); });
        tabsEl.append(b);
      });
    }

    function setKind(kind) {
      opts.kind = kind;
      if (opts.selectedByKind) selected = opts.selectedByKind[kind];
      const L = LABELS[kind];
      search.value = '';
      createForm.hidden = true;
      createBtn.hidden = !opts.allowCreate;
      $('[data-create-label]', dlg).textContent = L.create;
      nameInput.placeholder = L.placeholder;
      parentWrap.hidden = kind !== 'albums';
      if (kind === 'albums') {
        setFolderField(parentField, opts.defaultParent || '');
        // start obok bieżącego albumu (jego rodzeństwo), w innym razie poziom główny
        albumHere = opts.defaultParent ? albumParent(opts.defaultParent) : '';
      }
    }

    function render() {
      const q = search.value.trim().toLowerCase();
      renderTabs();
      crumbsEl.hidden = !browsing();
      if (browsing()) drawCrumbs(crumbsEl, albumHere, id => { albumHere = id; render(); });
      const items = browsing() ? albumKids(albumHere)
        : catalog[opts.kind].filter(it => !q || (it.path || it.name).toLowerCase().includes(q));
      const chosen = new Set([...selected].map(String));
      doneBtn.textContent = opts.doneLabel ? opts.doneLabel(selected) : 'Gotowe';
      if (opts.titleCount !== undefined) {
        const n = opts.titleCount();
        title.textContent = opts.title;
        if (n) {
          const c = document.createElement('span');
          c.className = 'title-count';
          c.textContent = n;
          title.append(c);
        }
      }
      list.innerHTML = '';
      if (!items.length) {
        const li = document.createElement('li');
        li.className = 'picker-empty';
        li.textContent = q ? 'Nic nie znaleziono'
          : (browsing() && albumHere ? 'Brak folderów w środku' : LABELS[opts.kind].empty);
        list.append(li);
      }
      items.forEach(it => {
        const li = document.createElement('li');
        const btn = document.createElement('button');
        btn.type = 'button';
        const st = opts.itemState ? opts.itemState(it, opts.kind) : (selected.has(it.id) ? 'on' : 'off');
        btn.className = 'picker-item' + (st === 'on' ? ' on' : '') + (st === 'partial' ? ' partial' : '')
          + (opts.mode === 'toggle' ? ' toggle' : '');
        if (opts.itemTitle) btn.title = opts.itemTitle(it, opts.kind);
        const mark = document.createElement('span');
        mark.className = 'pi-mark';
        const name = document.createElement('span');
        name.className = 'pi-name';
        name.textContent = q && it.path ? it.path : it.name;
        btn.append(mark);
        if (opts.kind === 'albums') btn.insertAdjacentHTML('beforeend', FOLDER_SVG.replace('<svg ', '<svg class="pi-folder" '));
        btn.append(name);
        btn.addEventListener('click', () => choose(it, btn));
        li.append(btn);
        if (browsing()) {
          // strzałka obok albumu otwiera go (podfoldery), sam album zaznacza się klikiem w nazwę
          li.className = 'pi-row';
          const enter = document.createElement('button');
          enter.type = 'button';
          enter.className = 'pi-enter';
          enter.title = 'Otwórz folder';
          const inside = [...albumSubtree(it.id)].filter(id => id !== String(it.id) && chosen.has(id)).length;
          enter.innerHTML = (inside ? `<span class="pi-inside" title="Zaznaczone w środku">${inside}</span>` : '')
            + `<span class="pi-count">${foldersLabel(albumKids(it.id).length)}</span>` + CHEV_SVG;
          enter.addEventListener('click', () => { albumHere = String(it.id); render(); });
          li.append(enter);
        }
        list.append(li);
      });
    }

    async function choose(it, btn) {
      if (opts.mode === 'toggle') {
        btn.disabled = true;
        try {
          selected = await opts.onToggle(it, !selected.has(it.id), opts.kind);
        } catch (err) { /* komunikat już pokazany */ }
        render();
      } else {
        dlg.close();
        opts.onPick(it);
      }
    }

    createBtn.addEventListener('click', () => {
      if (opts.kind === 'albums' && browsing()) setFolderField(parentField, albumHere);   // nowy album w bieżącym folderze
      createBtn.hidden = true;
      createForm.hidden = false;
      nameInput.value = search.value.trim();
      nameInput.focus();
    });
    $('[data-cancel-create]', dlg).addEventListener('click', () => { createForm.hidden = true; createBtn.hidden = false; });
    createForm.addEventListener('submit', async e => {
      e.preventDefault();
      const name = nameInput.value.trim();
      if (!name) return;
      const parent = opts.kind === 'albums' ? folderFieldValue(parentField) : '';
      if (opts.mode === 'toggle') {
        try {
          const res = await opts.onCreate(name, parent, opts.kind);
          addToCatalog(opts.kind, res.created);
          selected = res.selected;
          createForm.hidden = true;
          createBtn.hidden = false;
          search.value = '';
          render();
        } catch (err) { /* komunikat już pokazany */ }
      } else {
        dlg.close();
        opts.onCreate(name, parent);
      }
    });
    search.addEventListener('input', render);
    search.addEventListener('keydown', e => {
      if (e.key === 'Enter') {
        e.preventDefault();
        const first = $('.picker-item', list);
        if (first) first.click();
      }
    });

    function open(o) {
      opts = o;
      confirmed = false;
      selected = o.selected || new Set();
      title.textContent = o.title || LABELS[o.kind].title;
      setKind(o.kind);
      foot.hidden = o.mode !== 'toggle';
      render();
      dlg.showModal();
      search.focus();
    }
    return { open };
  })();

  // --- edycja relacji jednego zdjęcia (zapis od razu) ----------------------
  const ADD_TITLES = { persons: 'Kto jest na zdjęciu?', albums: 'Dodaj do albumu', printsets: 'Dodaj do wywołania' };

  function relationEditor(root, state) {
    // state: { photo } — wspólny obiekt, by podgląd mógł podmieniać zdjęcie
    const boxes = $$('[data-rel]', root);

    function draw() {
      const photo = state.photo;
      boxes.forEach(box => {
        const kind = box.dataset.rel;
        const chips = $('.rel-chips', box);
        chips.innerHTML = '';
        chips.hidden = !photo || !photo[kind].length;
        if (!photo) return;
        photo[kind].forEach(it => {
          const chip = document.createElement('span');
          chip.className = 'rel-chip rel-' + kind;
          const label = document.createElement('span');
          label.textContent = it.name;
          const x = document.createElement('button');
          x.type = 'button';
          x.title = 'Usuń';
          x.textContent = '×';
          x.addEventListener('click', async () => {
            x.disabled = true;
            try {
              state.photo = await updatePhoto(photo.id, { kind, op: 'remove', id: it.id });
              draw();
              toast('Zapisano');
            } catch (err) { x.disabled = false; }
          });
          chip.append(label, x);
          chips.append(chip);
        });
      });
    }

    boxes.forEach(box => {
      const kind = box.dataset.rel;
      const btn = $('[data-add-rel]', box);
      if (!btn || !Picker) return;
      btn.addEventListener('click', () => {
        const photo = state.photo;
        if (!photo) return;
        const ids = () => new Set(state.photo[kind].map(x => x.id));
        Picker.open({
          kind, mode: 'toggle', allowCreate: true, title: ADD_TITLES[kind], selected: ids(),
          async onToggle(it, on) {
            state.photo = await updatePhoto(state.photo.id, { kind, op: on ? 'add' : 'remove', id: it.id });
            draw();
            toast(on ? `Dodano: ${it.name}` : `Usunięto: ${it.name}`);
            return ids();
          },
          async onCreate(name, parent) {
            state.photo = await updatePhoto(state.photo.id, { kind, new_name: name, parent });
            draw();
            toast(`Dodano: ${name}`);
            return { created: state.photo.created, selected: ids() };
          },
        });
      });
    });
    return { draw };
  }

  // --- siatka: zaznaczanie + pasek akcji ------------------------------------
  const bulkForm = $('#bulk-form');
  let selectionCount = 0;
  let clearAlbumSelection = () => {};     // ustawiane niżej (zaznaczanie albumów)
  let resetBulkChanges = () => {};        // ustawiane niżej (wybrane, jeszcze niezapisane zmiany)
  let selectTile = null;
  if (bulkForm) {
    const bar = $('#bulkbar');
    const countEl = $('#bulk-count');
    const boxes = () => $$('input[name=ids]', bulkForm);
    let lastIndex = null;

    const refresh = () => {
      selectionCount = 0;
      boxes().forEach(cb => {
        cb.closest('.tile').classList.toggle('selected', cb.checked);
        if (cb.checked) selectionCount++;
      });
      countEl.textContent = selectionCount;
      if (selectionCount) clearAlbumSelection();   // zdjęcia albo albumy – jedno zaznaczenie naraz
      else resetBulkChanges();
      bar.classList.toggle('show', selectionCount > 0);
      bulkForm.classList.toggle('selecting', selectionCount > 0);
    };
    const setAll = on => { boxes().forEach(cb => (cb.checked = on)); refresh(); };

    bulkForm.addEventListener('click', e => {
      const cb = e.target.closest('input[name=ids]');
      if (!cb) return;
      const all = boxes();
      const idx = all.indexOf(cb);
      if (e.shiftKey && lastIndex !== null) {
        const [a, b] = [Math.min(idx, lastIndex), Math.max(idx, lastIndex)];
        for (let i = a; i <= b; i++) all[i].checked = cb.checked;
      }
      lastIndex = idx;
      refresh();
    });

    // Shift + klik w zdjęcie: zaznacza wszystko od ostatnio klikniętego do tego
    selectTile = (tile, shift) => {
      const all = boxes();
      const cb = $('input[name=ids]', tile);
      const idx = all.indexOf(cb);
      if (shift && lastIndex !== null) {
        const [a, b] = [Math.min(idx, lastIndex), Math.max(idx, lastIndex)];
        for (let i = a; i <= b; i++) all[i].checked = true;
      } else {
        cb.checked = !cb.checked;
      }
      lastIndex = idx;
      refresh();
    };
    // Shift nie zaznacza przy okazji tekstu na stronie
    bulkForm.addEventListener('mousedown', e => {
      if (e.shiftKey && e.target.closest('.tile')) e.preventDefault();
    });
    document.addEventListener('click', e => {
      const btn = e.target.closest('[data-select]');
      if (btn) setAll(btn.dataset.select === 'all');
    });
    bulkForm.addEventListener('submit', e => {
      saveScroll();
      const action = e.submitter && e.submitter.value;
      if (action === 'delete') {
        e.preventDefault();
        askConfirm({
          title: `Usunąć ${selectionCount} zdjęć?`,
          text: 'Zdjęcia zostaną usunięte z biblioteki. Tego nie można cofnąć.',
        }).then(ok => {
          if (!ok) return;
          bulkForm.elements.picker_action.value = 'delete';
          saveScroll(); bulkForm.submit();
        });
      }
    });
    document.addEventListener('keydown', e => {
      if (e.target.matches('input, select, textarea') || document.querySelector('dialog[open]')) return;
      if ((e.ctrlKey || e.metaKey) && e.key === 'a') { e.preventDefault(); setAll(true); }
      if (e.key === 'Escape') setAll(false);
    });

    // Osoby / Albumy / Do wywołania: jedno okno z zakładkami pokazuje, co już mają zaznaczone zdjęcia
    // (✓ – wszystkie, – – część). Klik zmienia stan; zmiany czekają na „Zapisz” w pasku.
    const BULK_FIELDS = { persons: 'person', albums: 'album', printsets: 'printset' };
    const KINDS = Object.keys(BULK_FIELDS);
    const pending = { persons: new Map(), albums: new Map(), printsets: new Map() };   // id → 'add' | 'remove'
    const newParents = {};              // nowy album → folder nadrzędny
    let base = { total: 0, persons: {}, albums: {}, printsets: {} };
    const dateInput = $('[data-bulk-date]', bulkForm);
    const saveBtn = $('[data-bulk-save]', bulkForm);

    const baseState = (kind, id) => {
      const n = base[kind][String(id)] || 0;
      return !n ? 'none' : n >= base.total ? 'all' : 'some';
    };
    const effState = (kind, id) => {
      const p = pending[kind].get(id);
      if (p === 'add') return 'on';
      if (p === 'remove') return 'off';
      const b = baseState(kind, id);
      return b === 'all' ? 'on' : b === 'some' ? 'partial' : 'off';
    };
    // kolejne kliknięcia: część → wszystkie → żadne → bez zmian
    function cycle(kind, id) {
      const b = baseState(kind, id);
      const p = pending[kind].get(id);
      let next;
      if (b === 'some') next = !p ? 'add' : p === 'add' ? 'remove' : null;
      else if (b === 'all') next = p ? null : 'remove';
      else next = p ? null : 'add';
      if (typeof id === 'string' && next !== 'add') {          // nowa pozycja – odznaczona znika
        pending[kind].delete(id);
        catalog[kind] = catalog[kind].filter(x => x.id !== id);
        return;
      }
      if (next) pending[kind].set(id, next); else pending[kind].delete(id);
    }
    const onSet = kind => new Set(catalog[kind].filter(it => effState(kind, it.id) === 'on').map(it => it.id));
    const changes = () => KINDS.reduce((n, k) => n + pending[k].size, 0);

    function refreshBulk() {
      $$('[data-bulk-pick]', bulkForm).forEach(btn => {
        const n = pending[btn.dataset.bulkPick].size;
        const badge = $('.pick-count', btn);
        badge.hidden = !n;
        badge.textContent = n;
      });
      saveBtn.disabled = !changes() && !dateInput.value;
      saveBtn.classList.toggle('ready', !saveBtn.disabled);
    }
    dateInput.addEventListener('input', refreshBulk);
    resetBulkChanges = () => {
      KINDS.forEach(k => {
        pending[k].clear();
        catalog[k] = catalog[k].filter(x => typeof x.id === 'number');
      });
      dateInput.value = '';
      refreshBulk();
    };

    async function pickMany(startKind) {
      const ids = $$('input[name=ids]:checked', bulkForm).map(cb => cb.value);
      try {
        const q = ids.map(id => 'ids=' + encodeURIComponent(id)).join('&');
        base = await (await fetch(bulkForm.dataset.selectionApi + '?' + q)).json();
      } catch (err) {
        base = { total: ids.length, persons: {}, albums: {}, printsets: {} };
      }
      const selectedByKind = {};
      KINDS.forEach(k => { selectedByKind[k] = onSet(k); });
      Picker.open({
        kind: startKind, tabs: KINDS, selectedByKind, selected: selectedByKind[startKind],
        mode: 'toggle', allowCreate: true,
        defaultParent: bulkForm.dataset.defaultParent || '',
        title: `Zaznaczone zdjęcia (${ids.length})`,
        doneLabel: () => 'Zapisz',
        tabCount: kind => pending[kind].size,
        itemState: (it, kind) => effState(kind, it.id),
        itemTitle: (it, kind) => {
          const n = base[kind][String(it.id)] || 0;
          const p = pending[kind].get(it.id);
          if (p === 'add') return 'Zostanie dodane do wszystkich zaznaczonych';
          if (p === 'remove') return 'Zostanie usunięte ze wszystkich zaznaczonych';
          return n ? `Jest na ${n} z ${base.total} zaznaczonych` : '';
        },
        onToggle(it, _, kind) {
          cycle(kind, it.id);
          selectedByKind[kind] = onSet(kind);
          return selectedByKind[kind];
        },
        onCreate(name, parent, kind) {
          const item = { id: 'new:' + name, name };
          if (kind === 'albums') {
            const p = catalog.albums.find(a => String(a.id) === String(parent));
            item.depth = p ? (p.depth || 0) + 1 : 0;
            item.path = p ? (p.path || p.name) + ' / ' + name : name;
            item.parent = parent || null;
            newParents[item.id] = parent || '';
          }
          pending[kind].set(item.id, 'add');
          selectedByKind[kind] = onSet(kind).add(item.id);
          return { created: item, selected: selectedByKind[kind] };
        },
        onClose() { refreshBulk(); },
      });
    }

    $$('[data-bulk-pick]', bulkForm).forEach(btn => btn.addEventListener('click', () => {
      if (Picker) pickMany(btn.dataset.bulkPick);
    }));

    // „Zapisz”: wszystkie wybrane zmiany (osoby, albumy, do wywołania, data) jednym zapisem
    saveBtn.addEventListener('click', () => {
      $$('.bulk-extra', bulkForm).forEach(el => el.remove());
      ['new_person', 'new_album', 'new_album_parent', 'new_printset'].forEach(n => (bulkForm.elements[n].value = ''));
      const put = (name, value) => {
        const input = document.createElement('input');
        input.type = 'hidden';
        input.className = 'bulk-extra';
        input.name = name;
        input.value = value;
        bulkForm.append(input);
      };
      KINDS.forEach(k => pending[k].forEach((op, id) => {
        const field = BULK_FIELDS[k];
        if (typeof id === 'number') { put(`${op}_${field}`, id); return; }
        put(`new_${field}`, id.slice(4));
        if (k === 'albums') put('new_album_parent', newParents[id]);   // w parze z new_album
      }));
      bulkForm.elements.picker_action.value = 'apply';
      saveScroll(); bulkForm.submit();
    });
    refreshBulk();

    // przeniesienie zaznaczonych do innego albumu (z bieżącego albumu albo ze wszystkich)
    function moveToAlbum(values) {
      $$('.bulk-extra', bulkForm).forEach(el => el.remove());
      const put = (name, value) => {
        const input = document.createElement('input');
        input.type = 'hidden';
        input.className = 'bulk-extra';
        input.name = name;
        input.value = value;
        bulkForm.append(input);
      };
      Object.entries(values).forEach(([k, v]) => put(k, v));
      put('move_from', bulkForm.dataset.moveFrom || '');
      bulkForm.elements.picker_action.value = 'move_album';
      saveScroll(); bulkForm.submit();
    }
    const moveBtn = $('[data-bulk-move]', bulkForm);
    if (moveBtn) moveBtn.addEventListener('click', () => {
      if (!FolderBrowser) return;
      const fromId = bulkForm.dataset.moveFrom || '';
      const from = bulkForm.dataset.albumName;
      FolderBrowser.open({
        title: from ? `Przenieś z „${from}” do…` : 'Przenieś do albumu',
        value: fromId ? albumParent(fromId) : '',
        current: fromId,
        allowRoot: false,
        chooseLabel: a => (a ? `Przenieś do „${a.name}”` : 'Wybierz album'),
        createSubmit: 'Utwórz i przenieś',
        onPick: id => moveToAlbum({ move_to: id }),
        onCreate: (name, parent) => moveToAlbum({ move_new: name, move_new_parent: parent || '' }),
      });
    });

    refresh();
  }

  // --- podgląd pełnoekranowy -----------------------------------------------
  const lb = $('#lightbox');
  if (lb) {
    const tiles = $$('.tile[data-id]');
    let deletedAny = false;
    const img = $('.lb-img', lb);
    const counter = $('.lb-counter', lb);
    const prevBtn = $('.lb-nav.prev', lb);
    const nextBtn = $('.lb-nav.next', lb);
    const dateEl = $('.lb-date', lb);
    const more = $('.lb-more', lb);
    const state = { photo: null };
    const editor = relationEditor(lb, state);
    let index = 0;
    let loadToken = 0;
    // sąsiednie strony siatki: strzałka za ostatnim zdjęciem przechodzi na następną stronę
    const gridEl = $('[data-fill-grid]');
    const pages = {
      prev: gridEl && gridEl.dataset.prevPage,
      next: gridEl && gridEl.dataset.nextPage,
      offset: gridEl ? Number(gridEl.dataset.offset) || 1 : 1,
      total: gridEl ? Number(gridEl.dataset.total) || tiles.length : tiles.length,
    };
    const RESUME_KEY = 'fotopick-lb-resume';
    function goPage(url, pos) {
      try { sessionStorage.setItem(RESUME_KEY, JSON.stringify({ pos, t: Date.now() })); } catch (err) { /* brak pamięci */ }
      img.classList.add('loading');
      location.href = url;
    }
    function step(delta) {
      const i = index + delta;
      if (i < 0) { if (pages.prev) goPage(pages.prev, 'last'); return; }
      if (i >= tiles.length) { if (pages.next) goPage(pages.next, 'first'); return; }
      show(i);
    }

    // obejrzenie nowego zdjęcia od razu zdejmuje oznaczenie „nowe”
    function markSeen(tile) {
      tile.classList.remove('is-new');
      updatePhoto(tile.dataset.id, { kind: 'seen', is_new: false }).then(() => {
        const label = $('.status-chip.is-new small');
        if (!label) return;
        const left = parseInt(label.textContent, 10) - 1;
        if (left > 0) label.textContent = `${left} do przejrzenia`;
        else label.closest('.status-chip').remove();
      }).catch(() => tile.classList.add('is-new'));
    }

    async function show(i) {
      resetZoom();
      index = Math.max(0, Math.min(tiles.length - 1, i));
      const tile = tiles[index];
      const token = ++loadToken;
      img.classList.add('loading');
      img.onload = () => img.classList.remove('loading');
      img.src = tile.dataset.full;
      counter.textContent = `${pages.offset + index} / ${pages.total}`;
      prevBtn.disabled = index === 0 && !pages.prev;
      nextBtn.disabled = index === tiles.length - 1 && !pages.next;
      prevBtn.title = index === 0 ? 'Poprzednia strona' : 'Poprzednie';
      nextBtn.title = index === tiles.length - 1 ? 'Następna strona' : 'Następne';
      more.href = $('a', tile).href;
      if (tile.classList.contains('is-new')) markSeen(tile);
      state.photo = null;
      dateEl.textContent = '';
      editor.draw();
      [tiles[index - 1], tiles[index + 1]].forEach(t => { if (t) new Image().src = t.dataset.full; });
      try {
        const resp = await fetch(apiUrl(tile.dataset.id));
        const data = await resp.json();
        if (token !== loadToken) return;
        state.photo = data;
        dateEl.textContent = data.date_display || 'brak daty';
        editor.draw();
      } catch (err) { dateEl.textContent = ''; }
    }

    tiles.forEach(tile => {
      $('[data-lightbox]', tile).addEventListener('click', e => {
        if (e.ctrlKey || e.metaKey || e.button !== 0) return;
        e.preventDefault();
        if (selectTile && (e.shiftKey || selectionCount > 0)) {   // w trybie zaznaczania klik zaznacza
          selectTile(tile, e.shiftKey);
          return;
        }
        show(tiles.indexOf(tile));
        lb.showModal();
      });
    });
    prevBtn.addEventListener('click', () => step(-1));
    nextBtn.addEventListener('click', () => step(1));
    $('.lb-stage', lb).addEventListener('click', e => { if (e.target.classList.contains('lb-stage')) lb.close(); });

    // --- powiększenie: klik powiększa wskazany fragment, ruch myszy przesuwa widok ---
    const frame = $('.lb-frame', lb);
    const zoomBtn = $('[data-lb-zoom]', lb);
    let zoom = 1;
    const ZOOM_DEFAULT = 2.5;
    function syncZoomBtn() {
      zoomBtn.setAttribute('aria-pressed', String(zoom > 1));
      zoomBtn.classList.toggle('is-zoomed', zoom > 1);
      zoomBtn.title = zoom > 1 ? 'Pomniejsz' : 'Powiększ';
    }
    function aimAt(clientX, clientY) {
      const r = frame.getBoundingClientRect();
      const x = Math.min(100, Math.max(0, ((clientX - r.left) / r.width) * 100));
      const y = Math.min(100, Math.max(0, ((clientY - r.top) / r.height) * 100));
      img.style.transformOrigin = `${x}% ${y}%`;
    }
    function setZoom(level, clientX, clientY) {
      zoom = level;
      const on = zoom > 1;
      if (on && clientX !== undefined) aimAt(clientX, clientY);
      if (!on) img.style.transformOrigin = '50% 50%';
      img.style.transform = on ? `scale(${zoom})` : '';
      frame.classList.toggle('zoomed', on);
      syncZoomBtn();
    }
    const resetZoom = () => setZoom(1);
    img.addEventListener('click', e => {
      if (zoom > 1) { resetZoom(); return; }
      setZoom(ZOOM_DEFAULT, e.clientX, e.clientY);
    });
    img.addEventListener('mousemove', e => { if (zoom > 1) aimAt(e.clientX, e.clientY); });
    // kółko myszy przy powiększeniu zmienia jego stopień (1,5× – 6×)
    frame.addEventListener('wheel', e => {
      if (zoom <= 1) return;
      e.preventDefault();
      const next = Math.min(6, Math.max(1.5, zoom * (e.deltaY < 0 ? 1.2 : 1 / 1.2)));
      setZoom(next, e.clientX, e.clientY);
    }, { passive: false });
    // przycisk lupy: powiększa środek zdjęcia albo pomniejsza
    zoomBtn.addEventListener('click', () => {
      if (zoom > 1) { resetZoom(); return; }
      const r = img.getBoundingClientRect();
      setZoom(ZOOM_DEFAULT, r.left + r.width / 2, r.top + r.height / 2);
    });
    syncZoomBtn();
    // Esc przy powiększeniu najpierw je wyłącza
    lb.addEventListener('cancel', e => { if (zoom > 1) { e.preventDefault(); resetZoom(); } });

    // --- ukrywanie panelu bocznego (zapamiętywane) ---
    const sideBtn = $('[data-lb-side]', lb);
    function setSide(visible) {
      lb.classList.toggle('side-hidden', !visible);
      sideBtn.setAttribute('aria-pressed', String(visible));
      sideBtn.title = visible ? 'Ukryj panel boczny (I)' : 'Pokaż panel boczny (I)';
      try { localStorage.setItem('fotopick-lb-side', visible ? '1' : '0'); } catch (err) { /* brak pamięci */ }
    }
    let sideStored = '1';
    try { sideStored = localStorage.getItem('fotopick-lb-side') || '1'; } catch (err) { /* brak pamięci */ }
    setSide(sideStored !== '0');
    sideBtn.addEventListener('click', () => setSide(lb.classList.contains('side-hidden')));

    lb.addEventListener('close', () => {
      resetZoom();
      img.removeAttribute('src');
      if (deletedAny) location.reload();   // odśwież liczniki i strony siatki
    });

    $('.lb-delete', lb).addEventListener('click', async () => {
      const tile = tiles[index];
      if (!tile) return;
      const ok = await askConfirm({
        title: 'Usunąć to zdjęcie?',
        text: 'Plik zostanie trwale usunięty z biblioteki, albumów i list do wywołania.',
      });
      if (!ok) return;
      try {
        const resp = await fetch(apiUrl(tile.dataset.id, 'usun/'), {
          method: 'POST', headers: { 'X-CSRFToken': csrf() },
        });
        if (!resp.ok) throw new Error(resp.status);
      } catch (err) {
        toast('Nie udało się usunąć zdjęcia', true);
        return;
      }
      deletedAny = true;
      tiles.splice(index, 1);
      tile.remove();
      pages.total = Math.max(0, pages.total - 1);
      if (!tiles.length) { lb.close(); return; }
      toast('Zdjęcie usunięte');
      show(Math.min(index, tiles.length - 1));
    });
    document.addEventListener('keydown', e => {
      if (!lb.open || ($('#picker') && $('#picker').open)) return;
      if (e.key === 'ArrowLeft') step(-1);
      if (e.key === 'ArrowRight') step(1);
      if ((e.key === 'i' || e.key === 'I') && !e.target.matches('input, select, textarea') && !$('#confirm[open]')) setSide(lb.classList.contains('side-hidden'));
    });
  }

  // po przejściu strzałką na sąsiednią stronę podgląd otwiera się dalej
  (function resumeLightbox() {
    let data = null;
    try {
      data = JSON.parse(sessionStorage.getItem('fotopick-lb-resume') || 'null');
      sessionStorage.removeItem('fotopick-lb-resume');
    } catch (err) { return; }
    if (!data || Date.now() - data.t > 15000) return;
    const all = $$('.tile[data-id]');
    if (!lb || !all.length) return;
    const tile = data.pos === 'last' ? all[all.length - 1] : all[0];
    $('[data-lightbox]', tile).click();
    // przewinięcie po ułożeniu siatki, by po zamknięciu podglądu być przy tym zdjęciu
    setTimeout(() => tile.scrollIntoView({ block: 'center' }), 0);
  })();

  // --- strona szczegółów zdjęcia --------------------------------------------
  const detail = $('#photo-detail');
  if (detail && $('#photo-data')) {
    const state = { photo: JSON.parse($('#photo-data').textContent) };
    relationEditor(detail, state).draw();

    const dateInput = $('#photo-date');
    dateInput.addEventListener('change', async () => {
      try {
        state.photo = await updatePhoto(state.photo.id, { kind: 'date', date: dateInput.value });
        toast(dateInput.value ? 'Zapisano datę' : 'Usunięto datę');
      } catch (err) { /* komunikat już pokazany */ }
    });

    const coverBtn = $('#cover-btn');
    const coverForm = $('#cover-form');
    if (coverBtn && Picker) {
      coverBtn.addEventListener('click', () => Picker.open({
        kind: 'albums', mode: 'pick', title: 'Okładka którego albumu?', allowCreate: false,
        onPick: it => {
          coverForm.action = coverForm.dataset.base.replace('/0/', `/${it.id}/`);
          coverForm.submit();
        },
      }));
    }

    const prev = $('#nav-prev');
    const next = $('#nav-next');
    document.addEventListener('keydown', e => {
      if (e.target.matches('input, select, textarea') || document.querySelector('dialog[open]')) return;
      if (e.key === 'ArrowLeft' && prev) location.href = prev.href;
      if (e.key === 'ArrowRight' && next) location.href = next.href;
    });
  }

  // --- okno „Dodaj zdjęcia” (album / do wywołania) ---------------------------
  const ap = $('#add-photos');
  if (ap) {
    const grid = $('.ap-grid', ap);
    const more = $('.ap-more', ap);
    const idsBox = $('.ap-ids', ap);
    const countEl = $('.ap-count', ap);
    const submit = $('.ap-submit', ap);
    const chosen = new Set();
    const persons = new Set();
    let page = 0;
    let loading = false;
    let loaded = false;
    let requestToken = 0;

    function query(nextPage) {
      const q = new URLSearchParams(ap.dataset.present);
      persons.forEach(id => q.append('person', id));
      $$('[data-filter]', ap).forEach(input => {
        if (input.type === 'checkbox') { if (input.checked) q.set(input.dataset.filter, '1'); }
        else if (input.value) q.set(input.dataset.filter, input.value);
      });
      q.set('page', nextPage);
      return q;
    }

    function syncChosen() {
      idsBox.innerHTML = '';
      chosen.forEach(id => {
        const input = document.createElement('input');
        input.type = 'hidden'; input.name = 'ids'; input.value = id;
        idsBox.append(input);
      });
      countEl.textContent = chosen.size ? `Zaznaczono: ${chosen.size}` : 'Nic nie zaznaczono';
      submit.disabled = !chosen.size;
      submit.textContent = chosen.size ? `Dodaj (${chosen.size})` : 'Dodaj';
    }

    let apAnchor = null;   // ostatnio kliknięty kafelek (dla Shift + klik)

    async function load(reset) {
      if (loading && !reset) return;
      const token = ++requestToken;
      loading = true;
      if (reset) { page = 0; grid.innerHTML = ''; grid.scrollTop = 0; apAnchor = null; }
      try {
        const resp = await fetch(ap.dataset.api + '?' + query(page + 1));
        const data = await resp.json();
        if (token !== requestToken) return;
        page = data.page;
        if (reset && !data.photos.length) {
          const empty = document.createElement('div');
          empty.className = 'ap-empty muted';
          empty.textContent = 'Brak zdjęć';
          grid.append(empty);
        }
        data.photos.forEach(ph => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'ap-tile' + (ph.present ? ' present' : '') + (chosen.has(ph.id) ? ' on' : '');
          const im = new Image();
          im.src = ph.thumb; im.alt = ''; im.loading = 'lazy';
          btn.append(im);
          btn.dataset.id = ph.id;
          if (ph.present) { btn.disabled = true; btn.title = 'Już dodane'; }
          btn.addEventListener('click', e => {
            const tiles = $$('.ap-tile', grid);
            const idx = tiles.indexOf(btn);
            if (e.shiftKey && apAnchor !== null && tiles[apAnchor]) {
              const [a, b] = [Math.min(idx, apAnchor), Math.max(idx, apAnchor)];
              tiles.slice(a, b + 1).forEach(t => {
                if (t.disabled) return;
                chosen.add(Number(t.dataset.id));
                t.classList.add('on');
              });
            } else {
              if (chosen.has(ph.id)) chosen.delete(ph.id); else chosen.add(ph.id);
              btn.classList.toggle('on', chosen.has(ph.id));
            }
            apAnchor = idx;
            syncChosen();
          });
          btn.addEventListener('mousedown', e => { if (e.shiftKey) e.preventDefault(); });
          grid.append(btn);
        });
        more.hidden = !data.has_next;
      } finally {
        if (token === requestToken) loading = false;
      }
    }

    $$('.ap-chip', ap).forEach(chip => chip.addEventListener('click', () => {
      const id = chip.dataset.person;
      if (persons.has(id)) persons.delete(id); else persons.add(id);
      chip.classList.toggle('on', persons.has(id));
      load(true);
    }));
    $$('[data-filter]', ap).forEach(input => input.addEventListener('change', () => load(true)));
    $('button', more).addEventListener('click', () => load(false));
    grid.addEventListener('scroll', () => {
      if (!more.hidden && grid.scrollTop + grid.clientHeight > grid.scrollHeight - 240) load(false);
    });
    document.addEventListener('click', e => {
      if (e.target.closest('[data-open="add-photos"]') && !loaded) { loaded = true; load(true); }
    });
    $$('[data-tab]', ap).forEach(tab => tab.addEventListener('click', () => {
      $$('[data-tab]', ap).forEach(t => t.classList.toggle('on', t === tab));
      $$('[data-pane]', ap).forEach(pane => { pane.hidden = pane.dataset.pane !== tab.dataset.tab; });
    }));
  }

  // --- przesyłanie: album docelowy (istniejący lub nowy) ---------------------
  const upAlbum = $('[data-upload-album]');
  if (upAlbum && Picker) {
    const form = upAlbum.closest('form');
    const chips = $('.rel-chips', upAlbum);
    const label = $('[data-album-label]', upAlbum);
    const pickLabel = $('[data-pick-label]', upAlbum);
    const setAlbum = (values, text) => {
      ['album', 'new_album', 'new_album_parent'].forEach(n => (form.elements[n].value = values[n] || ''));
      label.textContent = text || '';
      chips.hidden = !text;
      pickLabel.textContent = text ? 'Zmień album' : 'Wybierz lub utwórz album';
    };
    $('[data-pick-album]', upAlbum).addEventListener('click', () => {
      Picker.open({
        kind: 'albums', mode: 'pick', allowCreate: true, title: 'Do którego albumu?',
        onPick: it => setAlbum({ album: it.id }, it.path || it.name),
        onCreate: (name, parent) => {
          const p = parent ? (catalog.albums.find(a => String(a.id) === String(parent)) || {}) : {};
          setAlbum({ new_album: name, new_album_parent: parent || '' },
                   (p.path || p.name ? (p.path || p.name) + ' / ' : '') + name + ' (nowy)');
        },
      });
    });
    $('[data-clear-album]', upAlbum).addEventListener('click', () => setAlbum({}, ''));
  }

  // --- panel filtrów + okno wyboru filtra -----------------------------------
  const filterForm = $('#filter-form');
  if (filterForm) {
    const dialog = $('#filter-dialog');
    const addBtn = $('.add-filter-btn', filterForm);
    const apply = $('.apply-btn', filterForm);
    const blocks = $$('.filter-block', filterForm);
    const block = name => $(`.filter-block[data-filter="${name}"]`, filterForm);
    const advToggle = $('.fo-advanced-toggle', dialog);
    const advPane = $('.filter-options.advanced', dialog);
    advToggle.addEventListener('click', () => {
      advPane.hidden = !advPane.hidden;
      advToggle.setAttribute('aria-expanded', String(!advPane.hidden));
    });
    // po zamknięciu okna zaawansowane znów są zwinięte
    dialog.addEventListener('close', () => {
      advPane.hidden = true;
      advToggle.setAttribute('aria-expanded', 'false');
    });

    function sync() {
      let available = 0;
      $$('[data-add-filter]', dialog).forEach(opt => {
        const hidden = !block(opt.dataset.addFilter).hidden;
        opt.hidden = hidden;
        if (!hidden) available++;
      });
      addBtn.hidden = available === 0;
      // „Zaawansowane” znika, gdy wszystkie filtry zaawansowane są już dodane
      const advLeft = $$('.advanced [data-add-filter]', dialog).some(opt => !opt.hidden);
      advToggle.hidden = !advLeft;
      // „Zastosuj” potrzebne tylko dla pól wpisywanych i wielokrotnego wyboru (daty, rozmiar, wymiary)
      apply.hidden = !blocks.some(b => !b.hidden && (b.hasAttribute('data-needs-apply') || $('input[type=date], input[type=number]', b)));
    }

    $$('[data-add-filter]', dialog).forEach(opt => opt.addEventListener('click', () => {
      const b = block(opt.dataset.addFilter);
      b.hidden = false;
      b.classList.add('appear');
      dialog.close();
      sync();
      const pick = $('[data-pick-persons]', b);
      if (pick) { pick.click(); return; }   // filtr osób: od razu okno wyboru
      const first = $('input:not([type=radio]):not([type=checkbox])', b);
      if (first) first.focus();
    }));

    $$('[data-remove-filter]', filterForm).forEach(btn => btn.addEventListener('click', () => {
      const b = btn.closest('.filter-block');
      $$('input', b).forEach(input => {
        if (input.type === 'checkbox') input.checked = false;
        else if (input.type === 'radio') input.checked = input.hasAttribute('data-default');
        else input.value = '';
      });
      b.hidden = true;
      sync();
      if (b.dataset.active) filterForm.submit();
    }));

    $$('[data-autosubmit]', filterForm).forEach(input => input.addEventListener('change', () => filterForm.submit()));

    // filtry „Osoby”, „Bez osób” i „Albumy”: „+” otwiera okno wyboru, × usuwa pozycję z filtra
    $$('[data-pick-persons]', filterForm).forEach(pickBtn => {
      if (!Picker) return;
      const field = pickBtn.dataset.pickPersons;
      const kind = pickBtn.dataset.pickKind || 'persons';
      const blockEl = pickBtn.closest('.filter-block');
      const personIds = () => new Set($$('input[name=' + field + ']', blockEl).map(i => Number(i.value)));
      pickBtn.addEventListener('click', () => {
        const before = personIds();
        const current = new Set(before);
        Picker.open({
          kind, mode: 'toggle', allowCreate: false, title: pickBtn.dataset.pickTitle, selected: current,
          onToggle(it, on) {
            if (on) current.add(it.id); else current.delete(it.id);
            return new Set(current);
          },
          onClose() {
            const same = before.size === current.size && [...before].every(id => current.has(id));
            if (same) return;
            const box = $('.filter-persons', blockEl);
            box.innerHTML = '';
            current.forEach(id => {
              const input = document.createElement('input');
              input.type = 'hidden'; input.name = field; input.value = id;
              box.append(input);
            });
            filterForm.submit();
          },
        });
      });
    });
    $$('[data-unpick-person]', filterForm).forEach(btn => btn.addEventListener('click', () => {
      btn.closest('.rel-chip').remove();
      filterForm.submit();
    }));
    sync();
  }

  // --- zaznaczanie kilku albumów naraz (kafelki folderów) ---------------------
  const albumBar = $('#album-bar');
  if (albumBar) {
    const checks = () => $$('.album-check');
    const albumForm = $('#albums-bulk-form');
    let lastAlbum = null;
    let chosenIds = [];
    const refreshAlbums = () => {
      chosenIds = [];
      checks().forEach(cb => {
        cb.closest('.folder-tile').classList.toggle('selected', cb.checked);
        if (cb.checked) chosenIds.push(cb.value);
      });
      const n = chosenIds.length;
      $('[data-album-count]', albumBar).textContent = n;
      $('[data-album-noun]', albumBar).textContent = plural(n, 'album', 'albumy', 'albumów');
      albumBar.classList.toggle('show', n > 0);
      document.body.classList.toggle('albums-selecting', n > 0);
      if (!n) albumBar.dispatchEvent(new Event('albums-cleared'));
      if (n) {   // zaznaczenie albumów czyści zaznaczenie zdjęć
        const none = $('[data-select="none"]');
        if (none && $$('input[name=ids]:checked').length) none.click();
      }
    };
    const setAllAlbums = on => { checks().forEach(cb => (cb.checked = on)); refreshAlbums(); };
    clearAlbumSelection = () => { if (chosenIds.length) setAllAlbums(false); };
    const toggleAlbum = (cb, shift) => {
      const all = checks();
      const idx = all.indexOf(cb);
      if (shift && lastAlbum !== null) {
        const [a, b] = [Math.min(idx, lastAlbum), Math.max(idx, lastAlbum)];
        for (let i = a; i <= b; i++) all[i].checked = true;
      }
      lastAlbum = idx;
      refreshAlbums();
    };
    document.addEventListener('click', e => {
      const cb = e.target.closest('.album-check');
      if (cb) { toggleAlbum(cb, e.shiftKey); return; }
      // w trybie zaznaczania klik w kafelek albumu zaznacza go zamiast otwierać
      const link = e.target.closest('.folder-link');
      if (link && (chosenIds.length || e.shiftKey)) {
        e.preventDefault();
        const box = $('.album-check', link.closest('.folder-tile'));
        if (!e.shiftKey) box.checked = !box.checked; else box.checked = true;
        toggleAlbum(box, e.shiftKey);
        return;
      }
      const sel = e.target.closest('[data-albums-select]');
      if (sel) setAllAlbums(sel.dataset.albumsSelect === 'all');
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && chosenIds.length && !document.querySelector('dialog[open]')) setAllAlbums(false);
    });

    const submitAlbums = (fields, extraForm, multi = []) => {
      const form = extraForm || albumForm;
      $$('.bulk-extra', form).forEach(el => el.remove());
      ['parent', 'new_folder', 'printset', 'new_printset', 'mode'].forEach(n => (form.elements[n].value = ''));
      multi.forEach(([k, v]) => {
        const input = document.createElement('input');
        input.type = 'hidden'; input.className = 'bulk-extra'; input.name = k; input.value = v;
        form.append(input);
      });
      Object.entries(fields).forEach(([k, v]) => {
        if (form.elements[k] && !(form.elements[k] instanceof RadioNodeList)) { form.elements[k].value = v; return; }
        const input = document.createElement('input');
        input.type = 'hidden'; input.className = 'bulk-extra'; input.name = k; input.value = v;
        form.append(input);
      });
      chosenIds.forEach(id => {
        const input = document.createElement('input');
        input.type = 'hidden'; input.className = 'bulk-extra'; input.name = 'album_ids'; input.value = id;
        form.append(input);
      });
      saveScroll();
      form.submit();
    };
    const many = () => `${chosenIds.length} ${plural(chosenIds.length, 'album', 'albumy', 'albumów')}`;

    // przeniesienie i do wywołania czekają na „Zapisz”
    let pendingMove = null;               // { parent, newFolder, label }
    const pendingPrint = new Set();       // id listy albo 'new:Nazwa'
    const moveBtn = $('[data-albums-move]', albumBar);
    const printBtn = $('[data-albums-printset]', albumBar);
    const albumSave = $('[data-albums-save]', albumBar);
    const refreshAlbumChanges = () => {
      const target = $('.pick-target', moveBtn);
      target.hidden = !pendingMove;
      target.innerHTML = '';
      if (pendingMove) {
        target.append('→ ' + pendingMove.label);
        const x = document.createElement('span');
        x.className = 'pick-clear';
        x.title = 'Nie przenoś';
        x.textContent = '×';
        x.addEventListener('click', e => { e.stopPropagation(); pendingMove = null; refreshAlbumChanges(); });
        target.append(x);
      }
      const badge = $('.pick-count', printBtn);
      badge.hidden = !pendingPrint.size;
      badge.textContent = pendingPrint.size;
      albumSave.disabled = !pendingMove && !pendingPrint.size;
      albumSave.classList.toggle('ready', !albumSave.disabled);
    };
    const resetAlbumChanges = () => {
      pendingMove = null;
      pendingPrint.clear();
      catalog.printsets = catalog.printsets.filter(x => typeof x.id === 'number');
      refreshAlbumChanges();
    };
    albumBar.addEventListener('albums-cleared', resetAlbumChanges);

    moveBtn.addEventListener('click', () => {
      if (!FolderBrowser) return;
      const parents = new Set(chosenIds.map(albumParent));
      const common = parents.size === 1 ? [...parents][0] : undefined;
      FolderBrowser.open({
        title: `Przenieś ${many()}`,
        selfMany: chosenIds,
        value: pendingMove && !pendingMove.newFolder ? pendingMove.parent : (common || ''),
        stayAt: common,
        chooseLabel: a => (a ? `Przenieś do „${a.name}”` : 'Przenieś na poziom główny'),
        createNoun: 'folder',
        createSubmit: 'Utwórz',
        onPick: parent => {
          pendingMove = { parent, newFolder: '', label: parent ? albumPath(parent) : 'poziom główny' };
          refreshAlbumChanges();
        },
        onCreate: (name, parent) => {
          pendingMove = { parent, newFolder: name, label: (parent ? albumPath(parent) + ' / ' : '') + name + ' (nowy)' };
          refreshAlbumChanges();
        },
      });
    });
    printBtn.addEventListener('click', () => {
      if (!Picker) return;
      Picker.open({
        kind: 'printsets', mode: 'toggle', allowCreate: true, selected: new Set(pendingPrint),
        title: 'Do wywołania',
        titleCount: () => pendingPrint.size,
        doneLabel: () => 'Zapisz',
        onToggle(it, on) {
          if (on) pendingPrint.add(it.id);
          else {
            pendingPrint.delete(it.id);
            if (typeof it.id === 'string') catalog.printsets = catalog.printsets.filter(x => x.id !== it.id);
          }
          return new Set(pendingPrint);
        },
        onCreate(name) {
          const item = { id: 'new:' + name, name };
          pendingPrint.add(item.id);
          return { created: item, selected: new Set(pendingPrint) };
        },
        onClose() { refreshAlbumChanges(); },
      });
    });
    albumSave.addEventListener('click', () => {
      const fields = { action: 'apply' };
      if (pendingMove) Object.assign(fields, { move: '1', parent: pendingMove.parent || '', new_folder: pendingMove.newFolder });
      const extra = [];
      pendingPrint.forEach(id => extra.push(typeof id === 'number' ? ['printset', id] : ['new_printset', id.slice(4)]));
      submitAlbums(fields, null, extra);
    });
    refreshAlbumChanges();
    $('[data-albums-download]', albumBar).addEventListener('click', () => {
      const q = chosenIds.map(id => 'ids=' + encodeURIComponent(id)).join('&');
      location.href = albumBar.dataset.downloadUrl + '?' + q;
    });
    $('[data-albums-delete]', albumBar).addEventListener('click', () => {
      // foldery w środku zaznaczonych (bez tych, które same są zaznaczone)
      const chosen = new Set(chosenIds.map(String));
      const inner = new Set();
      chosenIds.forEach(id => albumSubtree(id).forEach(x => { if (!chosen.has(x)) inner.add(x); }));
      if (!inner.size) {
        askConfirm({ title: `Usunąć ${many()}?`, text: 'Zdjęcia zostaną w bibliotece.' }).then(ok => {
          if (ok) submitAlbums({ action: 'delete', mode: 'all' });
        });
        return;
      }
      const dlg = $('#album-delete');
      const form = $('form', dlg);
      const oldAction = form.action;
      form.action = albumBar.dataset.bulkUrl;
      $$('.bulk-extra', form).forEach(el => el.remove());
      const add = (k, v) => {
        const input = document.createElement('input');
        input.type = 'hidden'; input.className = 'bulk-extra'; input.name = k; input.value = v;
        form.append(input);
      };
      add('action', 'delete');
      add('next', location.pathname + location.search);
      chosenIds.forEach(id => add('album_ids', id));
      $('[data-ad-title]', dlg).textContent = `Usunąć ${many()}?`;
      $('[data-ad-all]', dlg).textContent = `usunie też ${inner.size} ${plural(inner.size, 'folder', 'foldery', 'folderów')} w środku`;
      $('[data-ad-only]', dlg).textContent = 'foldery w środku przejdą poziom wyżej';
      dlg.addEventListener('close', () => { $$('.bulk-extra', form).forEach(el => el.remove()); form.action = oldAction; }, { once: true });
      saveScroll();
      dlg.showModal();
    });
  }

  // --- menu albumu: edycja i usuwanie z karty -------------------------------
  const folderEdit = $('#folder-edit');
  document.addEventListener('click', e => {
    const editBtn = e.target.closest('[data-folder-edit]');
    const deleteBtn = e.target.closest('[data-folder-delete]');
    if (!editBtn && !deleteBtn) return;
    const card = e.target.closest('.album-card-wrap');
    const d = card.dataset;
    if (editBtn && folderEdit) {
      const form = $('form', folderEdit);
      form.action = d.editUrl;
      form.elements.name.value = d.name;
      fillCoverPicker($('.cover-picker', folderEdit), d.albumId, d.cover);
      // folder nadrzędny: okno folderów pomija sam album i jego podfoldery
      setFolderField($('[data-folder-field]', form), d.parent || '', d.albumId);
      folderEdit.showModal();
      form.elements.name.focus();
    }
    if (deleteBtn) askAlbumDelete(d.albumId, d.name, d.deleteUrl);
  });
  document.addEventListener('click', e => {
    const btn = e.target.closest('[data-album-delete]');
    if (btn) askAlbumDelete(btn.dataset.albumDelete, btn.dataset.name, btn.dataset.deleteUrl);
  });

  // „Dodaj do wywołania” z menu albumu: cały album do wybranej lub nowej listy
  document.addEventListener('click', e => {
    const btn = e.target.closest('[data-album-printset]');
    if (!btn || !Picker) return;
    const form = $('#album-printset-form');
    const send = (printset, newName) => {
      form.action = btn.dataset.albumPrintset;
      form.elements.printset.value = printset || '';
      form.elements.new_printset.value = newName || '';
      form.submit();
    };
    Picker.open({
      kind: 'printsets', mode: 'pick', allowCreate: true,
      title: `Dodaj „${btn.dataset.name}” do wywołania`,
      onPick: it => send(it.id, ''),
      onCreate: name => send('', name),
    });
  });

  // do wywołania: „Dodaj album” — wybór albumu w oknie folderów
  const psAlbumBtn = $('[data-printset-album]');
  if (psAlbumBtn && FolderBrowser) psAlbumBtn.addEventListener('click', () => {
    const photos = n => `${n} ${plural(n, 'zdjęcie', 'zdjęcia', 'zdjęć')}`;
    FolderBrowser.open({
      title: 'Dodaj cały album',
      allowRoot: false,
      meta: a => photos(a.total || 0),
      canChoose: a => (a.total || 0) > 0,
      chooseLabel: a => (!a ? 'Wybierz album' : a.total ? `Dodaj „${a.name}” (${photos(a.total)})` : 'Album jest pusty'),
      onPick: id => {
        const form = $('#printset-album-form');
        form.action = psAlbumBtn.dataset.printsetAlbum;
        form.elements.album.value = id;
        form.submit();
      },
    });
  });

  // przenoszenie całego albumu (razem z folderami w środku) w oknie folderów
  document.addEventListener('click', e => {
    const btn = e.target.closest('[data-album-move]');
    if (!btn || !FolderBrowser) return;
    const id = btn.dataset.albumMove;
    const form = $('#album-move-form');
    const send = (parent, newFolder) => {
      form.action = btn.dataset.moveUrl;
      form.elements.parent.value = parent || '';
      form.elements.new_folder.value = newFolder || '';
      form.submit();
    };
    const current = albumParent(id);
    FolderBrowser.open({
      title: `Przenieś album „${btn.dataset.name}”`,
      self: id,                       // nie do niego samego ani do jego podfolderów
      value: current,
      stayAt: current,
      chooseLabel: a => (a ? `Przenieś do „${a.name}”` : 'Przenieś na poziom główny'),
      createNoun: 'folder',
      createSubmit: 'Utwórz i przenieś',
      onPick: parent => send(parent, ''),
      onCreate: (name, parent) => send(parent, name),
    });
  });

  // polska odmiana: 1 folder, 2–4 foldery, 5+ folderów
  function plural(n, one, few, many) {
    if (n === 1) return one;
    const d = n % 10, h = n % 100;
    return d >= 2 && d <= 4 && (h < 12 || h > 14) ? few : many;
  }

  // usuwanie albumu: gdy ma foldery w środku, pytamy czy usunąć je razem z nim
  function askAlbumDelete(id, name, url) {
    const dlg = $('#album-delete');
    const form = $('form', dlg);
    form.action = url;
    const inner = albumSubtree(id).size - 1;
    if (inner <= 0) {
      askConfirm({ title: `Usunąć album „${name}”?`, text: 'Zdjęcia zostaną w bibliotece.' }).then(ok => {
        if (!ok) return;
        const mode = document.createElement('input');
        mode.type = 'hidden'; mode.name = 'mode'; mode.value = 'all';
        form.append(mode);
        form.submit();
      });
      return;
    }
    const a = albumById(id);
    const parent = a && a.parent ? albumById(a.parent) : null;
    $('[data-ad-title]', dlg).textContent = `Usunąć album „${name}”?`;
    $('[data-ad-all]', dlg).textContent = `usunie też ${inner} ${plural(inner, 'folder', 'foldery', 'folderów')} w środku`;
    $('[data-ad-only]', dlg).textContent = parent
      ? `foldery w środku trafią do „${parent.name}”`
      : 'foldery w środku trafią na poziom główny';
    dlg.showModal();
  }

  // --- zdjęcie albumu (okładka) w oknie edycji ---------------------------------
  async function fillCoverPicker(box, albumId, coverId) {
    if (!box) return;
    const token = String(Date.now() + Math.random());
    box.dataset.token = token;
    const input = $('input[name=cover]', box);
    const grid = $('.cover-grid', box);
    input.value = coverId || '';
    grid.innerHTML = '';
    const option = (id, content) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cover-opt' + (String(id) === String(input.value) ? ' on' : '');
      btn.dataset.id = id;
      btn.append(content);
      btn.addEventListener('click', () => {
        input.value = id;
        $$('.cover-opt', grid).forEach(o => o.classList.toggle('on', o === btn));
      });
      grid.append(btn);
    };
    const auto = document.createElement('span');
    auto.className = 'cover-auto';
    auto.textContent = 'Auto';
    option('', auto);
    for (let page = 1; page <= 10; page++) {
      const resp = await fetch(`${box.dataset.api}?in_tree=${albumId}&page=${page}`);
      const data = await resp.json();
      if (box.dataset.token !== token) return;  // okno otwarto ponownie — nowsze ładowanie wygrywa
      data.photos.forEach(ph => {
        const im = new Image();
        im.src = ph.thumb; im.alt = ''; im.loading = 'lazy';
        option(ph.id, im);
      });
      if (!data.has_next) break;
    }
  }
  const editAlbum = $('#edit-album');
  if (editAlbum) {
    const box = $('.cover-picker', editAlbum);
    const initial = $('input[name=cover]', box).value;
    document.addEventListener('click', e => {
      if (e.target.closest('[data-open="edit-album"]')) fillCoverPicker(box, editAlbum.dataset.albumId, initial);
    });
    if (editAlbum.open) fillCoverPicker(box, editAlbum.dataset.albumId, initial);
  }

  // --- przejście na wpisaną stronę (Enter lub opuszczenie pola) ---------------
  $$('[data-page-jump]').forEach(input => {
    const go = () => {
      const max = Number(input.max) || 1;
      const n = Math.min(max, Math.max(1, Math.round(Number(input.value)) || 1));
      input.value = n;
      if (String(n) !== input.defaultValue) location.href = input.dataset.pageJump + n;
    };
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); go(); }   // Enter nie wysyła formularza akcji
    });
    input.addEventListener('change', go);
    input.addEventListener('focus', () => input.select());
  });

  // --- wielkość kafelków: małe / średnie / duże --------------------------------
  const TILE_SIZES = { small: 100, medium: 160, large: 260 };
  let tileSize = 'medium';
  try { if (TILE_SIZES[localStorage.getItem('fotopick-tile')]) tileSize = localStorage.getItem('fotopick-tile'); } catch (err) { /* brak pamięci */ }
  const markTileSize = () => $$('[data-tile-size]').forEach(b => b.classList.toggle('on', b.dataset.tileSize === tileSize));
  // pełna strona wypełnia równe rzędy: liczba kolumn to dzielnik liczby kafelków na stronie
  // (np. 120 zdjęć → 8, 10 lub 12 kolumn), kafelki mogą być przez to nieco większe
  function fitGrid(grid) {
    const gap = parseFloat(getComputedStyle(grid).columnGap) || 0;
    const tile = Math.min(TILE_SIZES[tileSize], window.innerWidth * 0.44);
    const fit = Math.max(1, Math.floor((grid.clientWidth + gap) / (tile + gap)));
    const n = grid.dataset.hasNext ? grid.children.length : Number(grid.dataset.perPage) || grid.children.length;
    let cols = fit;
    for (let c = fit; c >= Math.max(1, Math.ceil(fit * 0.75)); c--) {
      if (n % c === 0) { cols = c; break; }
    }
    grid.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
  }
  const fillGrids = () => $$('[data-fill-grid]').forEach(fitGrid);
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(fillGrids);
    $$('[data-fill-grid]').forEach(g => ro.observe(g));
  } else {
    window.addEventListener('resize', fillGrids);
  }
  $$('[data-tile-size]').forEach(btn => btn.addEventListener('click', () => {
    tileSize = btn.dataset.tileSize;
    document.documentElement.style.setProperty('--tile', TILE_SIZES[tileSize] + 'px');
    try { localStorage.setItem('fotopick-tile', tileSize); } catch (err) { /* brak pamięci */ }
    markTileSize();
    fillGrids();
  }));
  markTileSize();
  fillGrids();

  // --- strefa przeciągnij-i-upuść --------------------------------------------
  const zone = $('#dropzone');
  if (zone) {
    const input = $('input[type=file]', zone);
    const list = $('#file-list');
    const submit = $('#upload-submit');
    const show = () => {
      const files = Array.from(input.files);
      const size = files.reduce((s, f) => s + f.size, 0) / 1024 / 1024;
      list.innerHTML = '';
      if (files.length) {
        const strong = document.createElement('strong');
        strong.textContent = `${files.length} plików (${size.toFixed(1)} MB)`;
        list.append(strong);
        files.slice(0, 50).forEach(f => { list.append(document.createElement('br'), f.name); });
        if (files.length > 50) list.append(document.createElement('br'), '…');
      }
      submit.disabled = !files.length;
    };
    input.addEventListener('change', show);
    ['dragenter', 'dragover'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.add('over'); }));
    ['dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.remove('over'); }));
    zone.addEventListener('drop', e => { input.files = e.dataTransfer.files; show(); });
    zone.closest('form').addEventListener('submit', () => {
      submit.disabled = true;
      submit.textContent = 'Wgrywanie i przetwarzanie…';
    });
  }
})();
