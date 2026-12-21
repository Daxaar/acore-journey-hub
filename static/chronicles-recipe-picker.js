'use strict';
window.chroniclesRecipePicker = function chroniclesRecipePicker($, { request, onApply }) {
  const MAX_SPELLS = 100;
  const MAX_BYTES = 768;
  const recipeList = window.JourneyHubRecipeList;
  const modal = $('recipe-picker-modal');
  const openBtn = $('recipe-picker-open');
  if (!modal || !openBtn || !recipeList) {
    return { clearCache() {}, close() {} };
  }

  const tooltip = recipeList.createTooltipController($('recipe-picker-tooltip'));
  const cache = new Map();
  let activeSkill = 171;
  let activeSource = 0;
  let activeRecipes = [];
  let recipeById = new Map();
  let selectedIds = new Set();
  let mismatchedIds = new Set();
  let collapsedGroups = new Set();
  let loadSeq = 0;
  let loading = false;

  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  function parseInitialIds(raw) {
    const ids = [];
    const seen = new Set();
    let invalidTokens = 0;
    for (const part of String(raw || '').split(',')) {
      const trimmed = part.trim();
      if (!trimmed) continue;
      if (/^\d{1,10}$/.test(trimmed)) {
        const num = Number(trimmed);
        if (num >= 1 && num <= 4294967295 && !seen.has(num)) {
          seen.add(num);
          ids.push(num);
        } else if (num < 1 || num > 4294967295) {
          invalidTokens++;
        }
      } else {
        invalidTokens++;
      }
    }
    return { ids, invalidTokens };
  }

  function allChosenSorted(extraId = null) {
    const combined = new Set([...selectedIds, ...mismatchedIds]);
    if (extraId !== null) combined.add(extraId);
    return [...combined].sort((a, b) => a - b);
  }

  function selectorByteLength(ids) {
    const head = activeSkill + ',' + activeSource;
    return ids.length ? (head + ';' + ids.join(',')).length : head.length;
  }

  function canAddId(id) {
    if (selectedIds.has(id) || mismatchedIds.has(id)) return true;
    const candidate = allChosenSorted(id);
    return candidate.length <= MAX_SPELLS && selectorByteLength(candidate) <= MAX_BYTES;
  }

  function updateStatusAndCounts(visibleCount) {
    const chosen = allChosenSorted();
    const bytes = selectorByteLength(chosen);
    const overLimit = chosen.length > MAX_SPELLS || bytes > MAX_BYTES;
    const atCap = chosen.length >= MAX_SPELLS || bytes >= MAX_BYTES - 2;

    $('recipe-picker-available-count').textContent = loading
      ? 'Loading recipes…'
      : visibleCount + ' shown of ' + activeRecipes.length + ' eligible';
    $('recipe-picker-selected-count').textContent = 'Selected (' + chosen.length + ' / ' + MAX_SPELLS + ')';
    $('recipe-picker-clear').disabled = chosen.length === 0;
    $('recipe-picker-apply').disabled = loading || overLimit;

    const status = $('recipe-picker-status');
    const notes = [];
    if (overLimit) {
      notes.push('Selection exceeds the server limit (' + chosen.length + ' / ' + MAX_SPELLS + ' IDs, ' + bytes + ' / ' + MAX_BYTES + ' bytes). Remove items before applying.');
    } else if (chosen.length) {
      notes.push(chosen.length + ' spell' + (chosen.length === 1 ? '' : 's') + ' (' + bytes + ' / ' + MAX_BYTES + ' bytes)');
      notes.push(chosen.length <= 10 ? 'Expandable checklist enabled.' : 'Displays X / N progress.');
      if (atCap) notes.push('Maximum limit reached.');
    } else {
      notes.push('No recipes selected — applying clears the explicit spell list.');
    }
    if (mismatchedIds.size) {
      notes.push(mismatchedIds.size + ' pre-existing ID' + (mismatchedIds.size === 1 ? '' : 's') + ' not eligible for this profession/source.');
    }
    status.textContent = notes.join(' · ');
    status.classList.toggle('is-warning', overLimit || mismatchedIds.size > 0);
  }

  function renderSelectedPane() {
    const container = $('recipe-picker-selected');
    container.replaceChildren();
    const matched = activeRecipes.filter(r => selectedIds.has(r.id));
    const mismatched = [...mismatchedIds].sort((a, b) => a - b);

    if (!matched.length && !mismatched.length) {
      container.append(el('p', 'Tick recipes on the left to add them to this achievement.', 'game-empty'));
      return;
    }

    if (matched.length) {
      const list = el('ul', null, 'recipe-picker-selected-list');
      for (const r of matched) {
        const item = el('li', null, 'recipe-picker-selected-item');
        const copy = el('div', null, 'recipe-picker-selected-copy');
        copy.append(
          el('strong', r.name + (r.rank ? ' · ' + r.rank : '')),
          el('small', r.group + ' · Spell #' + r.id)
        );
        tooltip.attach(copy, r.outputs?.[0] || null, r);
        const remove = el('button', '×', 'recipe-picker-remove');
        remove.type = 'button';
        remove.setAttribute('aria-label', 'Remove ' + r.name);
        remove.title = 'Remove ' + r.name;
        remove.addEventListener('click', () => {
          tooltip.hide();
          selectedIds.delete(r.id);
          renderAll();
        });
        item.append(copy, remove);
        list.append(item);
      }
      container.append(list);
    }

    if (mismatched.length) {
      container.append(el('p', 'Not eligible for current profession / source (kept unless removed):', 'recipe-picker-mismatch-heading'));
      const list = el('ul', null, 'recipe-picker-selected-list');
      for (const id of mismatched) {
        const item = el('li', null, 'recipe-picker-selected-item is-mismatch');
        const copy = el('div', null, 'recipe-picker-selected-copy');
        copy.append(el('strong', 'Spell #' + id), el('small', 'Does not match current profession/source filter'));
        const remove = el('button', '×', 'recipe-picker-remove');
        remove.type = 'button';
        remove.setAttribute('aria-label', 'Remove spell #' + id);
        remove.title = 'Remove spell #' + id;
        remove.addEventListener('click', () => {
          mismatchedIds.delete(id);
          renderAll();
        });
        item.append(copy, remove);
        list.append(item);
      }
      container.append(list);
    }
  }

  function renderListPane(focusSpellId = null) {
    tooltip.hide();
    const container = $('recipe-picker-list');
    const previousScroll = container.scrollTop;
    if (loading) {
      container.replaceChildren(el('p', 'Loading eligible recipes…', 'game-empty'));
      updateStatusAndCounts(0);
      return;
    }
    const filtered = recipeList.filterRecipes(activeRecipes, {
      search: $('recipe-picker-search').value,
      group: $('recipe-picker-subclass').value,
      slot: $('recipe-picker-slot').value,
      quality: $('recipe-picker-quality').value,
      includeReagents: false,
    });
    recipeList.renderGroups(container, filtered, r => {
      const checked = selectedIds.has(r.id);
      const disabled = !checked && !canAddId(r.id);
      const label = el('label', null, 'recipe-picker-row' + (checked ? ' is-selected' : '') + (disabled ? ' is-disabled' : ''));
      const checkbox = el('input');
      checkbox.type = 'checkbox';
      checkbox.value = String(r.id);
      checkbox.checked = checked;
      checkbox.disabled = disabled;
      checkbox.addEventListener('change', () => {
        if (checkbox.checked) {
          if (canAddId(r.id)) selectedIds.add(r.id);
        } else {
          selectedIds.delete(r.id);
        }
        renderAll(r.id);
      });
      const nameSpan = el('span', r.name + (r.rank ? ' · ' + r.rank : ''), 'recipe-picker-row-name');
      const metaText = '#' + r.id + (r.required_skill ? ' · Skill ' + r.required_skill : '');
      const meta = el('small', metaText, 'recipe-picker-row-meta');
      label.append(checkbox, nameSpan, meta);
      tooltip.attach(label, r.outputs?.[0] || null, r);
      return label;
    }, 'No eligible recipes match these filters.');
    for (const details of container.querySelectorAll('details.recipe-group')) {
      const name = details.querySelector('summary')?.textContent || '';
      if (collapsedGroups.has(name)) details.open = false;
      details.addEventListener('toggle', () => {
        if (details.open) collapsedGroups.delete(name);
        else collapsedGroups.add(name);
      });
    }
    container.scrollTop = previousScroll;
    if (focusSpellId !== null) {
      container.querySelector('input[type="checkbox"][value="' + focusSpellId + '"]')?.focus({ preventScroll: true });
    }
    updateStatusAndCounts(filtered.length);
  }

  function renderAll(focusSpellId = null) {
    renderListPane(focusSpellId);
    renderSelectedPane();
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
    activeSkill = Number($('recipe-profession').value) || 171;
    activeSource = Number($('recipe-source').value) || 0;
    const profSelect = $('recipe-profession');
    const sourceSelect = $('recipe-source');
    const profName = profSelect.options?.[profSelect.selectedIndex]?.text || ('Skill #' + activeSkill);
    const sourceName = sourceSelect.options?.[sourceSelect.selectedIndex]?.text || 'Any source';

    $('recipe-picker-title').textContent = 'Select ' + profName + ' recipes';
    $('recipe-picker-subtitle').textContent = 'Filtered to ' + sourceName + ' on this realm · Hover any recipe for details';
    $('recipe-picker-search').value = '';
    $('recipe-picker-subclass').value = '';
    $('recipe-picker-slot').value = '';
    $('recipe-picker-quality').value = '';

    const { ids, invalidTokens } = parseInitialIds($('recipe-spells').value);
    selectedIds = new Set();
    mismatchedIds = new Set();
    collapsedGroups = new Set();
    activeRecipes = [];
    recipeById = new Map();
    loading = true;
    modal.hidden = false;
    renderAll();
    $('recipe-picker-search').focus();

    const seq = ++loadSeq;
    const cacheKey = activeSkill + ':' + activeSource;
    try {
      let data = cache.get(cacheKey);
      if (!data) {
        data = await request('/api/professions/recipes?skill=' + encodeURIComponent(activeSkill) + '&source=' + encodeURIComponent(activeSource));
        cache.set(cacheKey, data);
      }
      if (seq !== loadSeq || modal.hidden) return;
      activeRecipes = data.recipes || [];
      recipeById = new Map(activeRecipes.map(r => [r.id, r]));
      for (const id of ids) {
        if (recipeById.has(id)) selectedIds.add(id);
        else mismatchedIds.add(id);
      }
      recipeList.populateFilters(activeRecipes, {
        subclassEl: $('recipe-picker-subclass'),
        slotEl: $('recipe-picker-slot'),
      });
      loading = false;
      renderAll();
      if (invalidTokens) {
        $('recipe-picker-status').textContent += ' · Ignored ' + invalidTokens + ' non-numeric entry in field.';
      }
    } catch (error) {
      if (seq !== loadSeq || modal.hidden) return;
      loading = false;
      $('recipe-picker-list').replaceChildren(el('p', error.message || 'Could not load recipes.', 'game-empty'));
      $('recipe-picker-available-count').textContent = 'Recipes unavailable';
      $('recipe-picker-apply').disabled = true;
      $('recipe-picker-status').textContent = error.message || 'Could not load recipes.';
      $('recipe-picker-status').classList.add('is-warning');
    }
  }

  openBtn.addEventListener('click', open);
  $('recipe-picker-close').addEventListener('click', close);
  $('recipe-picker-cancel').addEventListener('click', close);
  modal.addEventListener('click', event => { if (event.target === modal) close(); });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !modal.hidden) {
      event.preventDefault();
      close();
    }
  });
  $('recipe-picker-search').addEventListener('input', renderListPane);
  for (const id of ['recipe-picker-subclass', 'recipe-picker-slot', 'recipe-picker-quality']) {
    $(id).addEventListener('change', renderListPane);
  }
  $('recipe-picker-clear').addEventListener('click', () => {
    selectedIds.clear();
    mismatchedIds.clear();
    renderAll();
  });
  $('recipe-picker-apply').addEventListener('click', () => {
    const chosen = allChosenSorted();
    if (chosen.length > MAX_SPELLS || selectorByteLength(chosen) > MAX_BYTES) return;
    $('recipe-spells').value = chosen.join(',');
    if (onApply) onApply();
    close();
  });

  return {
    clearCache() { cache.clear(); },
    close,
  };
};
