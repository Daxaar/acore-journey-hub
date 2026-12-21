'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };

  function setStatus(message) {
    $('api-status').textContent = message || '';
  }

  function schemaLabel(schema) {
    if (!schema) return 'any';
    if (schema.$ref) return schema.$ref.split('/').pop();
    let label = schema.type || 'any';
    if (schema.minimum != null || schema.maximum != null) {
      label += ' (' + (schema.minimum ?? '') + '–' + (schema.maximum ?? '') + ')';
    }
    return label;
  }

  function buildUrl(baseUrl, path, inputs) {
    const params = new URLSearchParams();
    for (const [name, input] of inputs.entries()) {
      const value = input.value.trim();
      if (value !== '') params.set(name, value);
    }
    const qs = params.toString();
    return {
      relative: path + (qs ? '?' + qs : ''),
      absolute: (baseUrl || location.origin) + path + (qs ? '?' + qs : ''),
    };
  }

  function renderEndpoint(path, method, op, baseUrl) {
    const card = el('details', null, 'api-endpoint');
    const summary = el('summary');
    summary.append(
      el('span', method.toUpperCase(), 'api-method'),
      el('span', path, 'api-path'),
      el('span', op.summary || '', 'api-summary')
    );
    card.append(summary);

    const body = el('div', null, 'api-endpoint-body');
    if (op.description) body.append(el('p', op.description, 'api-endpoint-desc'));

    const params = op.parameters || [];
    if (params.length) {
      const table = el('table', null, 'api-params-table');
      const head = el('thead');
      const hr = el('tr');
      for (const h of ['Parameter', 'In', 'Type', 'Description']) hr.append(el('th', h));
      head.append(hr);
      table.append(head);
      const tbody = el('tbody');
      for (const p of params) {
        const tr = el('tr');
        const nameCell = el('td');
        nameCell.append(el('code', p.name));
        if (p.required) nameCell.append(el('span', 'required', 'api-req'));
        tr.append(
          nameCell,
          el('td', p.in || 'query'),
          el('td', schemaLabel(p.schema)),
          el('td', p.description || '')
        );
        tbody.append(tr);
      }
      table.append(tbody);
      body.append(table);
    }

    if (method.toLowerCase() === 'get') {
      const form = el('form', null, 'api-try-form');
      const inputs = new Map();
      for (const p of params) {
        if (p.in !== 'query') continue;
        const label = el('label', p.name + (p.required ? ' *' : ''));
        const input = el('input');
        input.type = 'text';
        input.name = p.name;
        input.placeholder = p.example != null ? 'e.g. ' + p.example : '';
        if (p.required && p.example != null) input.value = String(p.example);
        label.append(input);
        form.append(label);
        inputs.set(p.name, input);
      }

      const actions = el('div', null, 'api-try-actions');
      const sendBtn = el('button', 'Send request', 'gold-button');
      sendBtn.type = 'submit';
      const curlBtn = el('button', 'Copy curl', 'subtle-button');
      curlBtn.type = 'button';
      actions.append(sendBtn, curlBtn);
      form.append(actions);

      const responseBox = el('div', null, 'api-response-box');
      responseBox.hidden = true;
      const meta = el('div', null, 'api-response-meta');
      const pre = el('pre', null, 'api-response-pre');
      responseBox.append(meta, pre);

      curlBtn.addEventListener('click', async () => {
        const urls = buildUrl(baseUrl, path, inputs);
        const cmd = "curl -sS '" + urls.absolute.replace(/'/g, "'\\''") + "'";
        try {
          await navigator.clipboard.writeText(cmd);
          setStatus('Copied curl command for ' + urls.relative);
        } catch {
          setStatus(cmd);
        }
      });

      form.addEventListener('submit', async event => {
        event.preventDefault();
        const urls = buildUrl(baseUrl, path, inputs);
        sendBtn.disabled = true;
        responseBox.hidden = false;
        meta.replaceChildren(el('span', 'Requesting '), el('code', urls.relative));
        pre.textContent = 'Loading…';
        const started = performance.now();
        try {
          const response = await fetch(urls.relative, { cache: 'no-store' });
          const elapsed = Math.round(performance.now() - started);
          const text = await response.text();
          let formatted = text;
          try {
            formatted = JSON.stringify(JSON.parse(text), null, 2);
          } catch {}
          meta.replaceChildren(
            el('span', 'HTTP ' + response.status, response.ok ? 'api-status-ok' : 'api-status-err'),
            el('span', elapsed + ' ms'),
            el('code', urls.relative)
          );
          pre.textContent = formatted.length > 120000
            ? formatted.slice(0, 120000) + '\n… (truncated in explorer preview)'
            : formatted;
        } catch (err) {
          meta.replaceChildren(el('span', 'Request failed', 'api-status-err'));
          pre.textContent = err.message;
        } finally {
          sendBtn.disabled = false;
        }
      });

      body.append(form, responseBox);
    }

    const responses = op.responses || {};
    const codes = Object.keys(responses);
    if (codes.length) {
      const list = el('ul', null, 'api-responses-list');
      for (const code of codes) {
        const item = el('li');
        item.append(el('strong', code + ' '), document.createTextNode(responses[code].description || ''));
        list.append(item);
      }
      body.append(list);
    }

    card.append(body);
    return card;
  }

  async function init() {
    const specUrl = location.origin + '/api/openapi.json';
    $('spec-url-code').textContent = specUrl;
    $('copy-spec-url').addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(specUrl);
        setStatus('Copied ' + specUrl + ' — import directly in Postman.');
      } catch {
        setStatus('OpenAPI URL: ' + specUrl);
      }
    });

    try {
      const response = await fetch('/api/openapi.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status + ' loading OpenAPI spec.');
      const spec = await response.json();
      const baseUrl = spec.servers?.[0]?.url || location.origin;
      $('api-title').textContent = spec.info?.title || 'Journey Hub API';
      $('api-description').textContent = spec.info?.description || '';
      $('api-version').textContent = 'OpenAPI ' + (spec.openapi || '3.0.3') + ' · v' + (spec.info?.version || '0.1');

      const tagMeta = new Map((spec.tags || []).map(t => [t.name, t.description || '']));
      const grouped = new Map();
      for (const [path, methods] of Object.entries(spec.paths || {})) {
        for (const [method, op] of Object.entries(methods)) {
          const tag = op.tags?.[0] || 'General';
          if (!grouped.has(tag)) grouped.set(tag, []);
          grouped.get(tag).push({ path, method, op });
        }
      }

      const container = $('api-endpoints');
      container.replaceChildren();
      for (const [tag, entries] of grouped.entries()) {
        const section = el('section', null, 'api-tag-section');
        section.append(el('h2', tag));
        if (tagMeta.get(tag)) section.append(el('p', tagMeta.get(tag), 'api-tag-desc'));
        for (const entry of entries) {
          const card = renderEndpoint(entry.path, entry.method, entry.op, baseUrl);
          if (entry.path === '/api/professions/recipes') card.open = true;
          section.append(card);
        }
        container.append(section);
      }
    } catch (error) {
      $('api-description').textContent = 'Could not load OpenAPI specification.';
      setStatus(error.message);
    }
  }

  init();
})();
