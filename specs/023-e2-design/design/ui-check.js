// Рантайм-прогон UI-блока прототипа под DOM-шимом (ловит ReferenceError/TypeError в путях рендера и действий).
'use strict';
const fs = require('fs');
const html = fs.readFileSync(require('path').join(__dirname, 'prototype.html'), 'utf8');
const blocks = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const clickHandlers = [];
const els = {};
function fakeEl(tag) {
  const attrs = {};
  return {
    tagName: (tag || 'div').toUpperCase(), innerHTML: '', textContent: '', value: '', checked: false, hidden: false,
    style: {}, attrs,
    classList: { toggle() {}, add() {}, remove() {} },
    getAttribute(k) { return attrs[k] !== undefined ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = v; },
    addEventListener() {}, removeEventListener() {}, remove() {}, appendChild() {}, focus() {},
    querySelector() { return null; },
    getBoundingClientRect() { return { bottom: 100, left: 100, top: 80, right: 200, width: 100, height: 20 }; },
    closest(sel) { return attrs['data-act'] ? fakeEl() : null; },
    parentNode: null
  };
}
global.document = {
  querySelector(s) { els[s] = els[s] || fakeEl(); return els[s]; },
  querySelectorAll() { return []; },
  addEventListener(kind, fn) { if (kind === 'click') clickHandlers.push(fn); },
  createElement() { return fakeEl(); },
  body: fakeEl('body')
};
global.window = { innerHeight: 900, innerWidth: 1600 };
(0, eval)(blocks[0]);
(0, eval)(blocks[1]);

function fire(attrs) {
  const btn = fakeEl('button');
  Object.assign(btn.attrs, attrs);
  const ev = { target: btn, key: 'click' };
  btn.closest = function () { return btn; };
  clickHandlers.forEach(fn => fn(ev));
}
let steps = 0;
function step(name, fn) { try { fn(); steps++; console.log('ok:', name); } catch (e) { console.log('FAIL:', name, '→', e.message); process.exitCode = 1; } }

setTimeout(() => {
  step('render ready (pageHtml/plan)', () => fire({ 'data-act': 'noop' }));
  step('tab → compare', () => { fire({ 'data-act': 'tab', 'data-tab': 'cmp' }); fire({ 'data-act': 'tab', 'data-tab': 'plan' }); });
  step('month switch → янв', () => fire({ 'data-act': 'month', 'data-m': '3' }));
  step('dir filter', () => { fire({ 'data-act': 'dirf', 'data-d': 'Розница' }); fire({ 'data-act': 'dirf', 'data-d': 'all' }); });
  step('corr popover open', () => fire({ 'data-act': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' }));
  step('corr save (валидация пустых)', () => fire({ 'data-act': 'corr-save' }));
  step('corr save (заполнено)', () => { els['#corr-v'] = Object.assign(fakeEl('input'), { value: '-12345,50' }); els['#corr-b'] = Object.assign(fakeEl('textarea'), { value: 'Тестовое основание правки' }); fire({ 'data-act': 'corr-save' }); });
  step('transfer dialog open', () => fire({ 'data-act': 'trf', 'data-g': 'Цепи', 'data-m': '2' }));
  step('transfer add (валидация)', () => fire({ 'data-act': 'trf-add' }));
  step('transfer add (заполнено)', () => { els['#trf-from'] = Object.assign(fakeEl('select'), { value: '2026-12' }); els['#trf-m'] = Object.assign(fakeEl('input'), { value: '50000' }); els['#trf-b'] = Object.assign(fakeEl('textarea'), { value: 'Тест переноса' }); fire({ 'data-act': 'trf-add' }); });
  step('transfer revert seed t1', () => fire({ 'data-act': 'trf-revert', 'data-id': 't1' }));
  step('save dialog (предпросмотр)', () => fire({ 'data-act': 'save' }));
  step('save confirm → success', () => fire({ 'data-act': 'save-go' }));
  step('repeat demo (идемпотентность)', () => fire({ 'data-act': 'repeatdemo' }));
  step('stale banner + 409 + refresh', () => { fire({ 'data-act': 'sc', 'data-sc': 'stale' }); fire({ 'data-act': 'save' }); fire({ 'data-act': 'save-go' }); fire({ 'data-act': 'stale-refresh' }); });
  step('conflict + новая пачка', () => { fire({ 'data-act': 'sc', 'data-sc': 'conflict' }); fire({ 'data-act': 'save' }); fire({ 'data-act': 'save-go' }); fire({ 'data-act': 'conflict-retry' }); });
  step('reset drafts flow', () => { fire({ 'data-act': 'corr', 'data-d': 'Розница', 'data-g': 'Цепи', 'data-m': '3' }); els['#corr-v'] = Object.assign(fakeEl('input'), { value: '1000' }); els['#corr-b'] = Object.assign(fakeEl('textarea'), { value: 'Ещё основание' }); fire({ 'data-act': 'corr-save' }); fire({ 'data-act': 'resetdrafts' }); fire({ 'data-act': 'reset-yes' }); });
  step('empty scenario', () => fire({ 'data-act': 'sc', 'data-sc': 'empty' }));
  step('error scenario + retry', () => { fire({ 'data-act': 'sc', 'data-sc': 'error' }); fire({ 'data-act': 'retry' }); });
  step('big volume ×5', () => fire({ 'data-act': 'sc', 'data-sc': 'big' }));
  step('reset', () => fire({ 'data-act': 'sc', 'data-sc': 'reset' }));
  console.log('ui-runtime:', steps, 'steps, exit', process.exitCode || 0);
}, 700);
