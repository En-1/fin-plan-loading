// Рантайм-прогон UI-блока прототипа (итерация 3) под DOM-шимом:
// ловит ReferenceError/TypeError в путях рендера и действий новой формы.
'use strict';
const fs = require('fs');
const html = fs.readFileSync(require('path').join(__dirname, 'prototype.html'), 'utf8');
const blocks = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const handlers = { click: [], dblclick: [], keydown: [], input: [], change: [], focusout: [] };
const els = {};
function fakeEl(tag) {
  const attrs = {};
  return {
    tagName: (tag || 'div').toUpperCase(), innerHTML: '', textContent: '', value: '', checked: false, hidden: false,
    style: {}, attrs,
    classList: { toggle() {}, add() {}, remove() {}, contains() { return false; } },
    getAttribute(k) { return attrs[k] !== undefined ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = v; },
    addEventListener() {}, removeEventListener() {}, remove() {}, appendChild() {}, focus() {}, select() {},
    querySelector() { return null; },
    getBoundingClientRect() { return { bottom: 100, left: 100, top: 80, right: 200, width: 100, height: 20 }; },
    closest(sel) { return attrs['data-act'] ? fakeEl() : null; },
    parentNode: null
  };
}
global.document = {
  querySelector(s) { els[s] = els[s] || fakeEl(); return els[s]; },
  querySelectorAll() { return []; },
  addEventListener(kind, fn) { (handlers[kind] = handlers[kind] || []).push(fn); },
  createElement() { return fakeEl(); },
  getElementById(id) { return els['#' + id] || null; },
  body: fakeEl('body')
};
global.window = { innerHeight: 900, innerWidth: 1600 };
(0, eval)(blocks[0]);
(0, eval)(blocks[1]);

function fire(attrs, kind) {
  const btn = fakeEl('button');
  Object.assign(btn.attrs, attrs);
  const ev = { target: btn, key: 'click', preventDefault() {}, relatedTarget: null };
  btn.closest = function () { return btn; };
  (handlers[kind || 'click'] || []).forEach(fn => fn(ev));
}
function fireKey(attrs, key) {
  const inp = fakeEl('input');
  Object.assign(inp.attrs, attrs);
  const ev = { target: inp, key, preventDefault() {} };
  inp.closest = function () { return null; };
  handlers.keydown.forEach(fn => fn(ev));
}
let steps = 0, fails = 0;
function step(name, fn) { try { fn(); steps++; console.log('ok:', name); } catch (e) { fails++; console.log('FAIL:', name, '→', e.message); process.exitCode = 1; } }

setTimeout(() => {
  step('render ready (стр. Планирование)', () => fire({ 'data-act': 'noop' }));
  step('rail: свернуть/развернуть меню', () => fire({ 'data-act': 'rail' }));
  step('стр. Сравнение итогов и обратно', () => { fire({ 'data-act': 'tab', 'data-tab': 'cmp' }); fire({ 'data-act': 'tab', 'data-tab': 'plan' }); });
  step('мультивыбор месяцев: снять янв, вернуть', () => { fire({ 'data-act': 'msel', 'data-m': '3' }); fire({ 'data-act': 'msel', 'data-m': '3' }); });
  step('мультивыбор: последний месяц не снимается', () => fire({ 'data-act': 'msel', 'data-m': '2' }));
  step('замок: закрыть и открыть декабрь', () => { fire({ 'data-act': 'mlock', 'data-m': '2' }); fire({ 'data-act': 'mlock', 'data-m': '2' }); });
  step('замок: открыть ноябрь (M1 переезжает)', () => fire({ 'data-act': 'mlock', 'data-m': '1' }));
  step('фильтры строк: Подряд / Серебро', () => { fire({ 'data-act': 'fpod' }); fire({ 'data-act': 'fsilver' }); fire({ 'data-act': 'fpod' }); fire({ 'data-act': 'fsilver' }); });
  step('«?» блока (поповер происхождения)', () => { fire({ 'data-act': 'q', 'data-q': 'a' }); fire({ 'data-act': 'qclose' }); fire({ 'data-act': 'q', 'data-q': 'b' }); fire({ 'data-act': 'qclose' }); });
  step('срез: старт/горизонт/базис/остатки', () => { els['select'] = Object.assign(fakeEl('select'), {}); });
  step('инлайн-ввод корректировки: открыть, Esc, открыть, Enter', () => {
    fire({ 'data-act': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '' });
    fireKey({ id: 'inline-inp' }, 'Escape');
    fire({ 'data-act': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '15000' });
    fireKey({ id: 'inline-inp' }, 'Enter');
  });
  step('форма корректировки (⋯) с основанием', () => {
    fire({ 'data-act': 'corr-form', 'data-d': 'Розница', 'data-g': 'Цепи', 'data-m': '3' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { value: '-12345,50' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { value: 'Тестовое основание правки' });
    fire({ 'data-act': 'corr-save' });
  });
  step('форма корректировки: валидация пустых', () => {
    fire({ 'data-act': 'corr-form', 'data-d': 'Розница', 'data-g': 'Цепи', 'data-m': '3' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { value: '' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { value: '' });
    fire({ 'data-act': 'corr-save' });
    fire({ 'data-act': 'oclose' });
  });
  step('инлайн-ввод переноса (выпуск)', () => {
    fire({ 'data-act': 'trf', 'data-g': 'Цепи', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '50000' });
    fireKey({ id: 'inline-inp' }, 'Enter');
  });
  step('форма переноса (⋯): валидация и добавление', () => {
    fire({ 'data-act': 'trf-form', 'data-g': 'Цепи', 'data-m': '2' });
    fire({ 'data-act': 'trf-add' });
    els['#trf-from'] = Object.assign(fakeEl('select'), { value: '2026-12' });
    els['#trf-m'] = Object.assign(fakeEl('input'), { value: '30000' });
    els['#trf-b'] = Object.assign(fakeEl('textarea'), { value: 'Тест переноса' });
    fire({ 'data-act': 'trf-add' });
  });
  step('откат черновика из JS-тултипа', () => fire({ 'data-act': 'jt-revert', 'data-k': 'corr', 'data-d': 'Розница', 'data-g': 'Цепи', 'data-m': '3' }));
  step('откат сохранённого переноса (FR-031)', () => {
    fire({ 'data-act': 'trf-form', 'data-g': 'Цепи', 'data-m': '2' });
    fire({ 'data-act': 'trf-revert', 'data-id': 't1' });
  });
  step('сохранение: шаг 1 → шаг 2 (основания) → подтверждение', () => {
    fire({ 'data-act': 'save' });
    fire({ 'data-act': 'save-go2' });
    const fill = Object.assign(fakeEl('input'), { value: 'Основание на шаге 2' });
    fill.classList = { contains() { return true; } };
    const ev = { target: fill };
    handlers.input.forEach(fn => fn(ev));
    fire({ 'data-act': 'save-go' });
  });
  step('повтор запроса (идемпотентность)', () => fire({ 'data-act': 'repeatdemo' }));
  step('stale: баннер → 409 → обновить и переподтвердить', () => {
    fire({ 'data-act': 'sc', 'data-sc': 'stale' });
    fire({ 'data-act': 'corr', 'data-d': 'Клиенты ОСП', 'data-g': 'Массовка', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '7000' });
    fireKey({ id: 'inline-inp' }, 'Enter');
    fire({ 'data-act': 'save' }); fire({ 'data-act': 'save-go2' });
    els['.fillbasis'] = Object.assign(fakeEl('input'), { value: 'x' });
    const fb = Object.assign(fakeEl('input'), { value: 'Основание stale' });
    fb.classList = { contains() { return true; } };
    handlers.input.forEach(fn => fn({ target: fb }));
    fire({ 'data-act': 'save-go' });
    fire({ 'data-act': 'stale-refresh' });
  });
  step('конфликт + новая пачка', () => { fire({ 'data-act': 'sc', 'data-sc': 'conflict' }); fire({ 'data-act': 'save' }); fire({ 'data-act': 'save-go' }); fire({ 'data-act': 'conflict-retry' }); });
  step('сброс черновиков (двухшагово)', () => {
    fire({ 'data-act': 'corr', 'data-d': 'Е-ком', 'data-g': 'Цепи', 'data-m': '3' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '1000' });
    fireKey({ id: 'inline-inp' }, 'Enter');
    fire({ 'data-act': 'resetdrafts' }); fire({ 'data-act': 'reset-yes' });
  });
  step('стр. 2 (единая таблица) рендер', () => fire({ 'data-act': 'tab', 'data-tab': 'cmp' }));
  step('empty-сценарий', () => fire({ 'data-act': 'sc', 'data-sc': 'empty' }));
  step('error-сценарий + повтор', () => { fire({ 'data-act': 'sc', 'data-sc': 'error' }); fire({ 'data-act': 'retry' }); });
  step('большой объём ×5', () => fire({ 'data-act': 'sc', 'data-sc': 'big' }));
  step('сброс прототипа', () => fire({ 'data-act': 'sc', 'data-sc': 'reset' }));
  console.log('ui-runtime:', steps, 'steps, fails:', fails, ', exit', process.exitCode || 0);
}, 700);
