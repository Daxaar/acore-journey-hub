'use strict';
window.chroniclesCraftedItemPicker = function chroniclesCraftedItemPicker($, { request, onSelect }) {
  const recipeList = window.JourneyHubRecipeList;
  const modal = $('crafted-item-picker-modal');
  const openBtn = $('crafted-item-picker-open');
  if (!modal || !openBtn) {
    return { clearCache() {}, close() {}, getCachedItem() { return null; } };
  }

  const tooltip = recipeList ? recipeList.createTooltipController($('recipe-picker-tooltip')) : { attach() {}, hide() {} };
  const cache = new Map();
  let activeSkill = 202;
  let activeItems = [];
  let itemById = new Map();
  let chosenId = 0;
  let collapsedGroups = new Set();
  let loadSeq = 0;
  let loading = false;

  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  function yieldLabel(item) {
    const min = Number(item.min_yield) || 1;
    const max = Number(item.max_yield) || min;
    return min === max ? ('×' + min) : ('×' + min + '–' + max);
  }

  function iconImg(item) {
    if (!item || !item.icon) return null;
    const img = document.createElement('img');
    img.src = '/icons/' + encodeURIComponent(item.icon) + '.jpg';
    img.alt = '';
    img.width = 22;
    img.height = 22;
    img.className = 'crafted-picker-icon';
    return img;
  }

  function populateGroups(items) {
    const sel = $('crafted-item-picker-group');
    const current = sel.value;
    const groups = [...new Set(items.map(i => i.group).filter(Boolean))].sort((a, b) => (a === 'Other') - (b === 'Other') || a.localeCompare(b));
    sel.replaceChildren(new Option('All categories', ''));
    for (const grp of groups) sel.add(new Option(grp, grp));
    if (groups.includes(current)) sel.value = current;
  }

  function updateFooter(visibleCount) {
    $('crafted-item-picker-count').textContent = loading
      ? 'Loading crafted items…'
      : visibleCount + ' shown of ' + activeItems.length + ' craftable items';
    const chosen = chosenId ? itemById.get(chosenId) : null;
    const status = $('crafted-item-picker-status');
    status.classList.remove('is-warning');
    if (chosen) {
      status.textContent = 'Selected: ' + chosen.name + ' (#' + chosen.item_id + ', ' + yieldLabel(chosen) + ' per cast' + (chosen.is_vellum ? ', Vellum scroll' : '') + ')';
    } else {
      status.textContent = 'Click an item to select it, or choose "Any item" in the form for profession-wide tracking.';
    }
    $('crafted-item-picker-apply').disabled = loading || !chosen;
  }

  function filterItems() {
    const q = ($('crafted-item-picker-search').value || '').trim().toLowerCase();
    const grp = $('crafted-item-picker-group').value || '';
    const qualRaw = $('crafted-item-picker-quality').value;
    const qual = qualRaw === '' ? null : Number(qualRaw);
    const terms = q ? q.split(/\s+/).filter(Boolean) : [];
    return activeItems.filter(item => {
      if (grp && item.group !== grp) return false;
      if (qual !== null && item.quality !== qual) return false;
      if (terms.length) {
        const hay = [
          item.name || '',
          String(item.item_id),
          ...(item.recipes || []).map(r => r.name + ' ' + r.spell_id),
        ].join(' ').toLowerCase();
        if (!terms.every(t => hay.includes(t))) return false;
      }
      return true;
    });
  }

  function commitSelection() {
    const chosen = chosenId ? itemById.get(chosenId) : null;
    if (!chosen) return;
    $('crafted-item-id').value = String(chosen.item_id);
    if (onSelect) onSelect(chosen);
    close();
  }

  function renderList() {
    tooltip.hide();
    const container = $('crafted-item-picker-list');
    const prevScroll = container.scrollTop;
    if (loading) {
      container.replaceChildren(el('p', 'Loading craftable items…', 'game-empty'));
      updateFooter(0);
      return;
    }
    const filtered = filterItems();
    container.replaceChildren();
    if (!filtered.length) {
      container.append(el('p', 'No craftable items match these filters.', 'game-empty'));
      updateFooter(0);
      return;
    }
    const grouped = new Map();
    for (const item of filtered) {
      const grp = item.group || 'Other';
      if (!grouped.has(grp)) grouped.set(grp, []);
      grouped.get(grp).push(item);
    }
    for (const [grp, rows] of grouped.entries()) {
      const details = document.createElement('details');
      details.className = 'recipe-group';
      details.open = !collapsedGroups.has(grp);
      const summary = el('summary', grp + ' (' + rows.length + ')');
      details.append(summary);
      details.addEventListener('toggle', () => {
        if (details.open) collapsedGroups.delete(grp);
        else collapsedGroups.add(grp);
      });
      const list = el('div', null, 'crafted-picker-group-rows');
      for (const item of rows) {
        const selected = chosenId === item.item_id;
        const btn = el('button', null, 'recipe-picker-row crafted-picker-row' + (selected ? ' is-selected' : ''));
        btn.type = 'button';
        btn.setAttribute('aria-pressed', selected ? 'true' : 'false');
        const img = iconImg(item);
        if (img) btn.append(img);
        const nameSpan = el('span', item.name || ('Item #' + item.item_id),
          'recipe-picker-row-name' + (item.quality != null ? ' q-' + item.quality : ''));
        const metaParts = ['#' + item.item_id, yieldLabel(item) + '/cast'];
        if (item.is_vellum) metaParts.push('Vellum');
        if (item.required_skill) metaParts.push('Skill ' + item.required_skill);
        const meta = el('small', metaParts.join(' · '), 'recipe-picker-row-meta');
        btn.append(nameSpan, meta);
        btn.addEventListener('click', () => {
          chosenId = item.item_id;
          renderList();
        });
        btn.addEventListener('dblclick', () => {
          chosenId = item.item_id;
          commitSelection();
        });
        tooltip.attach(btn, item, null);
        list.append(btn);
      }
      details.append(list);
      container.append(details);
    }
    container.scrollTop = prevScroll;
    updateFooter(filtered.length);
  }

  function close() {
    if (modal.hidden) return;
    loadSeq++;
    loading = false;
    tooltip.hide();
    modal.hidden = true;
    openBtn.focus();
  }

  async function open() {
    activeSkill = Number($('crafted-profession').value) || 202;
    const profSelect = $('crafted-profession');
    const profName = profSelect.options?.[profSelect.selectedIndex]?.text || ('Skill #' + activeSkill);
    $('crafted-item-picker-title').textContent = 'Select ' + profName + ' crafted item';
    $('crafted-item-picker-subtitle').textContent = activeSkill === 333
      ? 'Includes Enchanting crafted items and Vellum scroll outputs · Double-click or click Select item'
      : 'Item-producing recipes for ' + profName + ' · Double-click or click Select item';
    $('crafted-item-picker-search').value = '';
    $('crafted-item-picker-group').value = '';
    $('crafted-item-picker-quality').value = '';

    const initialRaw = Number($('crafted-item-id').value) || 0;
    chosenId = initialRaw > 0 ? initialRaw : 0;
    collapsedGroups = new Set();
    activeItems = [];
    itemById = new Map();
    loading = true;
    modal.hidden = false;
    renderList();
    $('crafted-item-picker-search').focus();

    const seq = ++loadSeq;
    try {
      let data = cache.get(activeSkill);
      if (!data) {
        data = await request('/api/professions/crafted-items?skill=' + encodeURIComponent(activeSkill));
        cache.set(activeSkill, data);
      }
      if (seq !== loadSeq || modal.hidden) return;
      activeItems = data.items || [];
      itemById = new Map(activeItems.map(i => [i.item_id, i]));
      if (chosenId && !itemById.has(chosenId)) chosenId = 0;
      populateGroups(activeItems);
      loading = false;
      renderList();
    } catch (error) {
      if (seq !== loadSeq || modal.hidden) return;
      loading = false;
      $('crafted-item-picker-list').replaceChildren(el('p', error.message || 'Could not load crafted items.', 'game-empty'));
      $('crafted-item-picker-count').textContent = 'Crafted items unavailable';
      $('crafted-item-picker-apply').disabled = true;
      $('crafted-item-picker-status').textContent = error.message || 'Could not load crafted items.';
      $('crafted-item-picker-status').classList.add('is-warning');
    }
  }

  openBtn.addEventListener('click', open);
  $('crafted-item-picker-close').addEventListener('click', close);
  $('crafted-item-picker-cancel').addEventListener('click', close);
  $('crafted-item-picker-apply').addEventListener('click', commitSelection);
  modal.addEventListener('click', event => { if (event.target === modal) close(); });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !modal.hidden) {
      event.preventDefault();
      close();
    }
  });
  $('crafted-item-picker-search').addEventListener('input', renderList);
  $('crafted-item-picker-group').addEventListener('change', renderList);
  $('crafted-item-picker-quality').addEventListener('change', renderList);

  return {
    clearCache() { cache.clear(); },
    close,
    getCachedItem(skillId, itemId) {
      const data = cache.get(Number(skillId));
      return data ? (data.items || []).find(i => i.item_id === Number(itemId)) || null : null;
    },
  };
};
