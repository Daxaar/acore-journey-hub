'use strict';
window.JourneyHubRecipeList = (() => {
  const SLOT_NAMES = {
    0: 'Other / not equipped',
    1: 'Head',
    2: 'Neck',
    3: 'Shoulders',
    4: 'Shirt',
    5: 'Chest',
    6: 'Waist',
    7: 'Legs',
    8: 'Feet',
    9: 'Wrists',
    10: 'Hands',
    11: 'Finger',
    12: 'Trinket',
    13: 'One-hand weapon',
    14: 'Shield',
    15: 'Ranged',
    16: 'Back',
    17: 'Two-hand weapon',
    18: 'Bag',
    19: 'Tabard',
    20: 'Robes (chest)',
    21: 'Main hand',
    22: 'Off hand',
    23: 'Held in off hand',
    25: 'Thrown',
    26: 'Ranged',
    28: 'Relic',
  };

  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  function populateFilters(recipes, { subclassEl, slotEl } = {}) {
    if (subclassEl) {
      const previous = subclassEl.value;
      const groups = [...new Set(recipes.map(r => r.group))].sort();
      const first = el('option', 'All subclasses');
      first.value = '';
      subclassEl.replaceChildren(
        first,
        ...groups.map(name => {
          const opt = el('option', name);
          opt.value = name;
          return opt;
        })
      );
      if ([...subclassEl.options].some(o => o.value === previous)) subclassEl.value = previous;
    }
    if (slotEl) {
      const previousSlot = slotEl.value;
      const slots = [...new Set(recipes.map(r => r.outputs?.[0]?.slot || 0))]
        .sort((a, b) => (SLOT_NAMES[a] || '').localeCompare(SLOT_NAMES[b] || ''));
      const first = el('option', 'All slots');
      first.value = '';
      slotEl.replaceChildren(
        first,
        ...slots.map(id => {
          const opt = el('option', SLOT_NAMES[id] || 'Slot #' + id);
          opt.value = String(id);
          return opt;
        })
      );
      if ([...slotEl.options].some(o => o.value === previousSlot)) slotEl.value = previousSlot;
      slotEl.hidden = slots.length <= 1;
    }
  }

  function searchableText(recipe, includeReagents) {
    const parts = [recipe.name || '', String(recipe.id ?? '')];
    for (const out of recipe.outputs || []) {
      if (out?.name) parts.push(out.name);
    }
    if (includeReagents) {
      for (const reagent of recipe.reagents || []) {
        if (reagent?.name) parts.push(reagent.name);
      }
    }
    return parts.join(' ').toLowerCase();
  }

  function filterRecipes(recipes, {
    search = '',
    group = '',
    slot = '',
    quality = '',
    includeReagents = false,
    extraPredicate = null,
  } = {}) {
    const terms = String(search || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
    const slotNum = slot === '' || slot == null ? null : Number(slot);
    const qualityNum = quality === '' || quality == null ? null : Number(quality);
    return recipes.filter(r => {
      if (extraPredicate && !extraPredicate(r)) return false;
      if (group && r.group !== group) return false;
      if (slotNum !== null && (r.outputs?.[0]?.slot || 0) !== slotNum) return false;
      if (qualityNum !== null && !(r.outputs || []).some(item => item.quality === qualityNum)) return false;
      if (terms.length) {
        const haystack = searchableText(r, includeReagents);
        if (!terms.every(t => haystack.includes(t))) return false;
      }
      return true;
    });
  }

  function renderGroups(container, recipes, renderRow, emptyMessage) {
    container.replaceChildren();
    if (!recipes.length) {
      container.append(el('p', emptyMessage || 'No recipes match this view.', 'game-empty'));
      return;
    }
    const groups = new Map();
    for (const r of recipes) {
      let section = groups.get(r.group);
      if (!section) {
        section = el('details', null, 'recipe-group');
        section.open = true;
        section.append(el('summary', r.group));
        container.append(section);
        groups.set(r.group, section);
      }
      const row = renderRow(r);
      if (row) section.append(row);
    }
  }

  function createTooltipController(tooltipEl, onShow) {
    let anchor = null;
    function hide() {
      anchor?.removeAttribute('aria-describedby');
      anchor = null;
      if (tooltipEl) tooltipEl.hidden = true;
    }
    function attach(target, item, recipe = null) {
      if (!tooltipEl || !window.ItemTooltip) return;
      const show = event => {
        hide();
        if (onShow) onShow();
        anchor = target;
        window.ItemTooltip.render(tooltipEl, item, recipe);
        tooltipEl.hidden = false;
        target.setAttribute('aria-describedby', tooltipEl.id);
        window.ItemTooltip.position(tooltipEl, target, event?.type?.startsWith('mouse') ? event : null);
      };
      if (!target.matches('button,a,input,select,label')) target.tabIndex = 0;
      target.addEventListener('mouseenter', show);
      target.addEventListener('focusin', show);
      target.addEventListener('mousemove', event => {
        if (tooltipEl.hidden || anchor !== target) show(event);
        else window.ItemTooltip.position(tooltipEl, target, event);
      });
      target.addEventListener('mouseleave', hide);
      target.addEventListener('focusout', hide);
    }
    window.addEventListener('resize', hide);
    document.addEventListener('scroll', hide, true);
    document.addEventListener('keydown', event => { if (event.key === 'Escape') hide(); });
    return { attach, hide };
  }

  return { SLOT_NAMES, populateFilters, filterRecipes, renderGroups, createTooltipController };
})();
