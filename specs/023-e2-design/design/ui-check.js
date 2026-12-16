// Рантайм-прогон UI-блока прототипа (итерация 7) под DOM-шимом:
// ловит ReferenceError/TypeError в путях рендера и действий новых форм
// + структурные проверки итераций 4–6 (выравнивание шапки, порядок блоков,
// сквозные разделители, слои sticky, стр. 2 месяц/поля; кнопка ⤓ Excel — заглушка,
// редактор переноса «База ⟲ ± Плановый запуск», форма без обязательного основания,
// инлайн-ввод переноса по клику (итерация 6), тултипы стр. 2 — направления + переносы
// без служебной подписи-пояснения (итерация 7 — исправление итерации 6).
// 032/034/035 (окна fin-plan): scope-пары и индикатор (032), тройка
// «Базис/Версия/Слепок» и stale-переключение «Версии» (034), модель «эталон —
// цепочка — факт» (035): шапка одной строкой, список базисов — только эталоны,
// дефолты/чистый старт, флоу «Сохранить» 2 клика, stale доводит запись автоматом.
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
const D = globalThis.FPDATA;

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
/* 034: смена значения селекта тулбара (data-chg) — событие change. */
function fireChange(attrs, value) {
  const sel = fakeEl('select');
  Object.assign(sel.attrs, attrs);
  sel.value = value;
  const ev = { target: sel, preventDefault() {} };
  handlers.change.forEach(fn => fn(ev));
}
let steps = 0, fails = 0;
function step(name, fn) { try { fn(); steps++; console.log('ok:', name); } catch (e) { fails++; console.log('FAIL:', name, '→', e.message); process.exitCode = 1; } }

/* --- разбор сгенерированного HTML (итерация 4: шапка/разделители/слои) --- */
function pageHtml() { return els['#root'].innerHTML || ''; }
function grids(html) { return html.match(/<table class="grid">[\s\S]*?<\/table>/g) || []; }
function headRows(tbl) {
  const m = tbl.match(/<thead>([\s\S]*?)<\/thead>/);
  return m ? [...m[1].matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/g)].map(r => r[1]) : [];
}
function cellsOf(rowHtml) { return [...rowHtml.matchAll(/<(th|td)([^>]*)>([\s\S]*?)<\/\1>/g)].map(c => ({ attrs: c[2], html: c[3] })); }
function txt(s) { return s.replace(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim(); }
function attr(a, name) { const m = a.match(new RegExp(name + '="([^"]*)"')); return m ? m[1] : null; }
function gsepCount(s) { return (s.match(/gsep/g) || []).length; }
function monthGroups(mid) {
  const groups = [];
  cellsOf(mid).forEach(c => { if (/gsep/.test(c.attrs) || !groups.length) groups.push(0); groups[groups.length - 1]++; });
  return groups;
}

setTimeout(() => {
  step('render ready (стр. Планирование)', () => fire({ 'data-act': 'noop' }));
  step('rail: свернуть/развернуть меню', () => fire({ 'data-act': 'rail' }));
  step('стр. Сравнение итогов и обратно', () => { fire({ 'data-act': 'tab', 'data-tab': 'cmp' }); fire({ 'data-act': 'tab', 'data-tab': 'plan' }); });
  /* --- итерация 4: шапка, порядок блоков, разделители, слои --- */
  step('заказы: порядок блоков 1 уровня (ЗаяНеСогл → … → План новый)', () => {
    const top = cellsOf(headRows(grids(pageHtml())[0])[0]).map(c => txt(c.html));
    const want = ['Направление', 'Группа', 'ЗаяНеСогл', 'Остатки', 'План прошлый', 'ЗаяУтв', 'Коррект ручная', 'ЕщеЗаяв', 'План новый'];
    if (top.length !== want.length) throw new Error('ряд 1: ' + top.length + ' клеток вместо ' + want.length);
    want.forEach((w, i) => { if (top[i].indexOf(w) !== 0) throw new Error('блок #' + i + ': «' + top[i] + '» ≠ «' + w + '»'); });
  });
  step('заказы: верхний ряд строго по колонкам тела (colspan ↔ месяцы ↔ клетки)', () => {
    const t = grids(pageHtml())[0];
    const rows = headRows(t);
    const colspans = cellsOf(rows[0]).filter(c => !attr(c.attrs, 'rowspan')).map(c => +(attr(c.attrs, 'colspan') || 1));
    const groups = monthGroups(rows[1]);
    if (JSON.stringify(groups) !== JSON.stringify(colspans)) throw new Error('шапка↔месяцы: [' + groups + '] ≠ [' + colspans + ']');
    const body = t.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
    const dataRow = body.match(/<tr><td class="l">[\s\S]*?<\/tr>/);
    const cols = cellsOf(dataRow[0]).length;
    const span = 4 + colspans.reduce((a, b) => a + b, 0); /* 2 закреплённые + ЗаяНеСогл + Остатки */
    if (cols !== span) throw new Error('тело: ' + cols + ' клеток ≠ ' + span);
    if (cellsOf(rows[1]).length + 4 !== span) throw new Error('ряд 2 месяцев ≠ ' + (span - 4));
  });
  step('заказы: одномоментные колонки — объединённая ячейка на оба ряда', () => {
    const top = cellsOf(headRows(grids(pageHtml())[0])[0]);
    ['ЗаяНеСогл', 'Остатки'].forEach(w => {
      const c = top.find(x => txt(x.html).indexOf(w) === 0);
      if (!c) throw new Error('нет «' + w + '»');
      if (attr(c.attrs, 'rowspan') !== '2' || attr(c.attrs, 'colspan')) throw new Error('«' + w + '» не объединена на оба ряда');
    });
  });
  step('разделители блоков: сквозные через оба ряда шапки и строки (заказы + выпуск)', () => {
    const t = grids(pageHtml()); /* [0] заказы, [1] выпуск */
    const o = headRows(t[0]);
    if (gsepCount(o[0]) !== 6) throw new Error('заказы ряд 1: gsep=' + gsepCount(o[0]) + ' ≠ 6');
    if (gsepCount(o[1]) !== 5) throw new Error('заказы ряд 2: gsep=' + gsepCount(o[1]) + ' ≠ 5');
    const body = t[0].match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
    const dirhead = body.match(/<tr class="dirhead">[\s\S]*?<\/tr>/)[0];
    if (gsepCount(dirhead) !== 6) throw new Error('итог направления: gsep=' + gsepCount(dirhead) + ' ≠ 6');
    const dataRow = body.match(/<tr><td class="l">[\s\S]*?<\/tr>/)[0];
    if (gsepCount(dataRow) !== 6) throw new Error('строка данных: gsep=' + gsepCount(dataRow) + ' ≠ 6');
    const b = headRows(t[1]);
    if (gsepCount(b[0]) !== 5) throw new Error('выпуск ряд 1: gsep=' + gsepCount(b[0]) + ' ≠ 5');
    if (gsepCount(b[1]) !== 5) throw new Error('выпуск ряд 2: gsep=' + gsepCount(b[1]) + ' ≠ 5');
    const bbody = t[1].match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
    const bRow = bbody.match(/<tr><td class="l rsep">[\s\S]*?<\/tr>/)[0];
    if (gsepCount(bRow) !== 5) throw new Error('выпуск строка: gsep=' + gsepCount(bRow) + ' ≠ 5');
  });
  step('слои sticky: угловая > шапка закреплённой колонки > шапка полей > строки', () => {
    const css = html.match(/<style>([\s\S]*?)<\/style>/)[1];
    const z = re => { const m = css.match(re); if (!m) throw new Error('нет правила: ' + re); return +m[1]; };
    const corner = z(/tr:nth-child\(2\) th\.h1\{z-index:(\d+)\}/);
    const colhdr = z(/tr:nth-child\(2\) th\.h2\{z-index:(\d+)\}/);
    const row1 = z(/thead tr:nth-child\(1\) th\{top:0;z-index:(\d+)/);
    const row2 = z(/thead tr:nth-child\(2\) th\{top:24px;z-index:(\d+)/);
    const data = z(/td\.l\{position:sticky;left:0;background:#fff;z-index:(\d+)/);
    if (!(corner > colhdr && colhdr > row1 && row1 > row2 && row2 > data))
      throw new Error('слои ' + [corner, colhdr, row1, row2, data].join('/') + ' не монотонны');
  });
  step('строки итогов без текста-комментария (чистая строка ИТОГО)', () => {
    const h = pageHtml();
    if (/вкл\. скрытое серебро/.test(h)) throw new Error('«вкл. скрытое серебро» остался');
    if (/гр\. · итог/.test(h)) throw new Error('«N гр. · итог» остался');
    if (!/>Итого</.test(h)) throw new Error('нет строки Итого в выпуске');
  });
  step('мультивыбор месяцев: снять янв, вернуть', () => { fire({ 'data-act': 'msel', 'data-m': '3' }); fire({ 'data-act': 'msel', 'data-m': '3' }); });
  step('мультивыбор: последний месяц не снимается', () => fire({ 'data-act': 'msel', 'data-m': '2' }));
  step('замок: закрыть и открыть декабрь', () => { fire({ 'data-act': 'mlock', 'data-m': '2' }); fire({ 'data-act': 'mlock', 'data-m': '2' }); });
  step('замок: открыть ноябрь (M1 переезжает)', () => fire({ 'data-act': 'mlock', 'data-m': '1' }));
  step('фильтры строк: Подряд / Серебро', () => { fire({ 'data-act': 'fpod' }); fire({ 'data-act': 'fsilver' }); fire({ 'data-act': 'fpod' }); fire({ 'data-act': 'fsilver' }); });
  /* 030/П.5: Q4 закрыта решением «разрешить» — серебро-ввод доступен */
  step('030/П.5: серебро-строки заказов — корректировка вводима (нет locked, нет тултипа Q4)', () => {
    fire({ 'data-act': 'fsilver' });
    const h = pageHtml();
    if (/вопрос Q4/.test(h)) throw new Error('тултип «вопрос Q4 спеки» остался');
    if (/<td class="locked[^"]*"[^>]*>—<\/td>/.test(h)) throw new Error('locked-клетка «—» серебро-корректировки осталась');
    const svcRows = (h.match(/<tr class="svc">[\s\S]*?<\/tr>/g) || []);
    const withCorr = svcRows.filter(r => /data-act="corr"/.test(r));
    if (!withCorr.length) throw new Error('серебро-строка заказов без вводимой клетки «Коррект ручная»');
    if (!/не входит в ИТОГО/.test(h)) throw new Error('нет нейтральной пометки «не входит в ИТОГО»');
    fire({ 'data-act': 'fsilver' });
  });
  step('030/П.5: серебро-группы выпуска — перенос вводим (кнопка trf)', () => {
    const h = pageHtml();
    const svcRows = (h.match(/<tr class="svc">[\s\S]*?<\/tr>/g) || []);
    const withTrf = svcRows.filter(r => /data-act="trf"/.test(r));
    if (!withTrf.length) throw new Error('серебро-строка блока «Выпуск» без вводимой клетки «Перенос»');
  });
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
  step('клик по клетке «Перенос» — инлайн-инпут итога в клетке (итерация 6); Esc — отмена', () => {
    fire({ 'data-act': 'trf', 'data-g': 'Цепи', 'data-m': '3' });
    const h = pageHtml();
    if (h.indexOf('id="inline-inp"') < 0) throw new Error('нет инлайн-инпута в клетке переноса');
    if (h.indexOf('Перенос из') < 0) throw new Error('нет aria-label «Перенос из …» у инпута');
    if (h.indexOf('editing') < 0) throw new Error('клетка не в состоянии editing');
    const ov = els['#overlays'].innerHTML;
    if (ov.indexOf('trf-base') >= 0) throw new Error('одиночный клик открыл редактор «База ± запуск» (должен — инлайн)');
    fireKeyEl(Object.assign(fakeEl('input'), { id: 'inline-inp' }), 'Escape');
    if (pageHtml().indexOf('id="inline-inp"') >= 0) throw new Error('Esc не закрыл инлайн-инпут');
  });
  step('форма переноса (ссылка «список и откаты» из редактора): валидация и добавление', () => {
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
  /* 030/П.6: клик ⋯ открывает ТОЛЬКО редактор/форму — поповер jtip не показывается/не висит */
  step('030/П.6: клик ⋯ скрывает поповер jtip — открывается только форма корректировки', () => {
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* показать дек: клетка ввода видна */
    fire({ 'data-act': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '15000' });
    fireKeyEl(els['#inline-inp'], 'Enter');                 /* черновик 15 000 → маркер ● */
    if (pageHtml().indexOf('data-jtip="corr" data-d="Клиенты Сетевики" data-g="Массовка" data-m="2"') < 0)
      throw new Error('нет маркера черновика корректировки для наведения');
    els['#jtip'] = Object.assign(fakeEl('div'), { id: 'jtip' });
    fire({ 'data-jtip': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' }, 'mouseover');
    if (els['#jtip'].style.display !== 'block') throw new Error('jtip не открылся по mouseover маркера');
    fire({ 'data-act': 'corr-form', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' });
    if (els['#jtip'].style.display !== 'none') throw new Error('поповер jtip остался висеть при открытии формы ⋯');
    const ov = els['#overlays'].innerHTML;
    if (ov.indexOf('id="corr-v"') < 0) throw new Error('⋯ не открыл форму корректировки');
    fire({ 'data-act': 'oclose' });
    fire({ 'data-act': 'jt-revert', 'data-k': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' }); /* убрать черновик шага */
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* вернуть выбор месяцев как было */
  });
  step('030/П.6: клик ⋯ скрывает поповер jtip — открывается только редактор переноса', () => {
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* показать дек: маркер черновика виден */
    els['#jtip'] = Object.assign(fakeEl('div'), { id: 'jtip' });
    if (pageHtml().indexOf('data-jtip="trf" data-g="Цепи" data-m="2"') < 0)
      throw new Error('нет маркера черновика переноса для наведения');
    fire({ 'data-jtip': 'trf', 'data-g': 'Цепи', 'data-m': '2' }, 'mouseover');
    if (els['#jtip'].style.display !== 'block') throw new Error('jtip переноса не открылся по mouseover маркера');
    fire({ 'data-act': 'trf-ed', 'data-g': 'Цепи', 'data-m': '2' });
    if (els['#jtip'].style.display !== 'none') throw new Error('поповер jtip остался висеть при открытии редактора ⋯');
    const ov = els['#overlays'].innerHTML;
    if (ov.indexOf('id="trf-base"') < 0) throw new Error('⋯ не открыл редактор переноса');
    fire({ 'data-act': 'oclose' });
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* вернуть выбор месяцев как было */
  });
  /* 031/П.5: явные проверки ПОКАЗА тултипов (±/⋯/коррективка): не только флаг
     display, но и КОНТЕНТ поповера — класс «z-index/флип/клиппинг» гейты
     проглядели, живая приёмка 08.12 ловила «поповер не показывается».
     (Кнопка ± «выровнять перезаказ» — только в web-приложении; её якорь и
     подсказка — контрактным тестом web/src/plan/tooltip.test.ts.) */
  step('031/П.5: поповер jtip показывает КОНТЕНТ черновика корректировки (заголовок, значение, [Откатить])', () => {
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* показать дек: клетка ввода видна */
    fire({ 'data-act': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '15000' });
    fireKeyEl(els['#inline-inp'], 'Enter');                 /* черновик 15 000 → маркер ● */
    els['#jtip'] = Object.assign(fakeEl('div'), { id: 'jtip' });
    fire({ 'data-jtip': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' }, 'mouseover');
    if (els['#jtip'].style.display !== 'block') throw new Error('jtip не открылся по mouseover маркера');
    const html = els['#jtip'].innerHTML || '';
    if (html.indexOf('Черновик · не сохранён') < 0) throw new Error('в поповере нет заголовка черновика');
    if (html.indexOf('15\u00A0000,00') < 0) throw new Error('в поповере нет значения черновика (NBSP-группировка)');
    if (html.indexOf('Откатить') < 0) throw new Error('в поповере нет кнопки [Откатить]');
    fire({ 'data-act': 'jt-revert', 'data-k': 'corr', 'data-d': 'Клиенты Сетевики', 'data-g': 'Массовка', 'data-m': '2' }); /* убрать черновик шага */
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* вернуть выбор месяцев как было */
  });
  step('031/П.5: поповер jtip показывает КОНТЕНТ черновика переноса (пара X → X+1, итог)', () => {
    fire({ 'data-act': 'msel', 'data-m': '2' });
    els['#jtip'] = Object.assign(fakeEl('div'), { id: 'jtip' });
    fire({ 'data-jtip': 'trf', 'data-g': 'Цепи', 'data-m': '2' }, 'mouseover');
    if (els['#jtip'].style.display !== 'block') throw new Error('jtip переноса не открылся по mouseover маркера');
    const html = els['#jtip'].innerHTML || '';
    if (html.indexOf('Черновик переноса') < 0) throw new Error('в поповере нет заголовка черновика переноса');
    if (html.indexOf('→') < 0 || html.indexOf('−') < 0) throw new Error('в поповере нет пары месяцев с итогом ±');
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* вернуть выбор месяцев как было */
  });
  step('031/П.5: ⋯ клеток ввода несёт подсказку (data-tip формы/редактора)', () => {
    const h = pageHtml();
    if (h.indexOf('data-tip="Форма: значение, основание, история"') < 0)
      throw new Error('⋯ корректировки не несёт подсказку формы');
    if (h.indexOf('data-tip="Редактор «База ⟲ ± Плановый запуск = итог»') < 0)
      throw new Error('⋯ переноса не несёт подсказку редактора');
  });
  /* --- итерация 5: экспорт, редактор переноса, необязательное основание --- */
  const NF = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmtN = v => NF.format(v);
  function fireKeyEl(el, key) {
    const ev = { target: el, key, preventDefault() {} };
    handlers.keydown.forEach(fn => fn(ev));
  }
  step('⤓ Excel: кнопка в тулбаре + заглушка «реализация 024»', () => {
    const h = pageHtml();
    if (!/data-act="xlsx"/.test(h) || h.indexOf('⤓ Excel') < 0) throw new Error('кнопки ⤓ Excel в тулбаре нет');
    fire({ 'data-act': 'xlsx' });
    const ov = els['#overlays'].innerHTML;
    if (ov.indexOf('024') < 0) throw new Error('нет подписи «реализация — окно 024»');
    if (ov.indexOf('fin-plan_планирование_2026-11-19.xlsx') < 0) throw new Error('нет имени файла');
    if (ov.indexOf('что видно — то выгружается') < 0) throw new Error('нет правила «что видно — то выгружается»');
    if (ov.indexOf('Правки') < 0) throw new Error('нет листа «Правки»');
    if (ov.indexOf('exceljs/SheetJS') < 0) throw new Error('нет фронтовой генерации exceljs/SheetJS');
    fire({ 'data-act': 'oclose' });
  });
  step('редактор переноса (⋯/двойной клик): ⟲ (остаток заявки группы за X), ± запуск, итог-абсолют', () => {
    fire({ 'data-act': 'msel', 'data-m': '1' });            /* ноя виден: клетка закрытого месяца редактируема */
    const h1 = pageHtml();
    if (!/data-act="trf" data-g="Цепи" data-m="1"/.test(h1)) throw new Error('клетка «Перенос» ноября не редактируема');
    if (!/data-act="trf-ed" data-g="Цепи" data-m="1"/.test(h1)) throw new Error('нет кнопки ⋯ редактора в клетке переноса');
    fire({ 'data-act': 'trf-ed', 'data-g': 'Цепи', 'data-m': '1' });
    const ov0 = els['#overlays'].innerHTML;
    if (ov0.indexOf('id="trf-base"') < 0) throw new Error('⋯ не открыл редактор «База ± Плановый запуск»');
    if (ov0.indexOf('список и откаты') < 0) throw new Error('нет ссылки «список и откаты» в редакторе');
    const V = D.computeAll(D.buildFixture(1), D.seedManual(), 'v3');
    const ost = V.groups['Цепи'].ost[1];
    els['#trf-base'] = Object.assign(fakeEl('input'), { id: 'trf-base', value: '' });
    els['#trf-delta'] = Object.assign(fakeEl('input'), { id: 'trf-delta', value: '' });
    fire({ 'data-act': 'trf-fill' });
    const got = parseFloat(String(els['#trf-base'].value).replace(/\s/g, '').replace(',', '.'));
    if (!(Math.abs(got - ost) < 0.01)) throw new Error('⟲ подставил «' + got + '» ≠ остатку заявки ' + ost);
    els['#trf-delta'].value = '5000';
    fireKeyEl(els['#trf-delta'], 'Enter');
    fire({ 'data-act': 'save' });
    const h = els['#overlays'].innerHTML;
    const wantComp = 'База ' + fmtN(ost) + ' + запуск +' + fmtN(5000);
    if (h.indexOf(wantComp) < 0) throw new Error('нет состава «' + wantComp + '» в предпросмотре');
    if (h.indexOf(fmtN(D.r2(ost + 5000))) < 0) throw new Error('итог-абсолют ' + fmtN(D.r2(ost + 5000)) + ' не записан');
    fire({ 'data-act': 'oclose' });
    fire({ 'data-act': 'msel', 'data-m': '1' });
  });
  step('быстрый путь: печать числа в клетке = итог (инлайн-инпут, Enter — черновик)', () => {
    fire({ 'data-act': 'trf', 'data-g': 'Массовка', 'data-m': '3' });
    if (pageHtml().indexOf('id="inline-inp"') < 0) throw new Error('клик не открыл инлайн-инпут');
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '51000' });
    fireKeyEl(els['#inline-inp'], 'Enter');
    const h = pageHtml();
    if (h.indexOf('data-jtip="trf" data-g="Массовка" data-m="3"') < 0) throw new Error('нет маркера черновика ● у клетки переноса');
    if (!/class="cellbtn set draft" data-act="trf" data-g="Массовка"/.test(h)) throw new Error('клетка переноса не в состоянии draft');
    fire({ 'data-act': 'save' });
    const sv = els['#overlays'].innerHTML;
    if (sv.indexOf(fmtN(51000)) < 0) throw new Error('итог 51 000,00 не записан');
    if (sv.indexOf('основание не задано') < 0) throw new Error('перенос без основания не помечен на шаге 1');
    fire({ 'data-act': 'oclose' });
  });
  step('двойной клик по инлайн-инпуту переноса → редактор «База ± запуск» (с предзаполнением)', () => {
    fire({ 'data-act': 'trf', 'data-g': 'Массовка', 'data-m': '3' });
    const h1 = pageHtml();
    if (h1.indexOf('value="51000"') < 0) throw new Error('инлайн-инпут не предзаполнен итогом черновика');
    const inp = Object.assign(fakeEl('input'), { id: 'inline-inp' });
    handlers.dblclick.forEach(fn => fn({ target: inp, preventDefault() {} }));
    const ov = els['#overlays'].innerHTML;
    if (ov.indexOf('id="trf-base"') < 0) throw new Error('двойной клик не открыл редактор переноса');
    if (ov.indexOf('= Перенос') < 0) throw new Error('нет живого итога «= Перенос»');
    if (ov.indexOf('data-act="trf-fill"') < 0) throw new Error('нет кнопки ⟲');
    if (ov.indexOf('итог-абсолют') < 0) throw new Error('нет подписи «итог-абсолют»');
    if (ov.indexOf('data-act="trf-form"') < 0) throw new Error('нет ссылки «список и откаты» на форму');
    if (pageHtml().indexOf('id="inline-inp"') >= 0) throw new Error('инлайн-инпут не закрылся при открытии редактора');
    fire({ 'data-act': 'oclose' });
  });
  step('форма переноса: основание НЕобязательно при вводе (030/П.4 — опционально и при «Сохранить»)', () => {
    fire({ 'data-act': 'trf-form', 'data-g': 'Массовка', 'data-m': '2' });
    els['#trf-from'] = Object.assign(fakeEl('select'), { value: '2026-12' });
    els['#trf-m'] = Object.assign(fakeEl('input'), { value: '30000' });
    els['#trf-b'] = Object.assign(fakeEl('textarea'), { value: '' });
    fire({ 'data-act': 'trf-add' });
    fire({ 'data-act': 'save' });
    const h = els['#overlays'].innerHTML;
    if (h.indexOf('основание не задано') < 0) throw new Error('перенос без основания не помечен на шаге 1');
    if (h.indexOf(fmtN(30000)) < 0) throw new Error('перенос из формы с пустым основанием не записан');
    fire({ 'data-act': 'oclose' });
  });
  step('сохранение: диалог сверки → основания → «Записать» (035/П.5 — одно действие, ступеней нет)', () => {
    fire({ 'data-act': 'save' });
    fire({ 'data-act': 'save-go2' });
    const fill = Object.assign(fakeEl('input'), { value: 'Основание на шаге 2' });
    fill.classList = { contains() { return true; } };
    const ev = { target: fill };
    handlers.input.forEach(fn => fn(ev));
    fire({ 'data-act': 'save-go' });
  });
  step('повтор запроса (идемпотентность)', () => fire({ 'data-act': 'repeatdemo' }));
  step('сброс черновиков (двухшагово)', () => {
    fire({ 'data-act': 'corr', 'data-d': 'Е-ком', 'data-g': 'Цепи', 'data-m': '3' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '1000' });
    fireKey({ id: 'inline-inp' }, 'Enter');
    fire({ 'data-act': 'resetdrafts' }); fire({ 'data-act': 'reset-yes' });
  });
  step('стр. 2 (единая таблица) рендер', () => fire({ 'data-act': 'tab', 'data-tab': 'cmp' }));
  step('стр. 2: верх — МЕСЯЦ, второй — поля; разделители между блоками полей', () => {
    const t = grids(pageHtml())[0];
    const rows = headRows(t);
    const top = cellsOf(rows[0]);
    if (txt(top[0].html) !== 'Группа') throw new Error('ряд 1[0]: ' + txt(top[0].html));
    const ms = top.slice(1);
    if (ms.length < 1) throw new Error('ряд 1: нет блоков месяцев');
    ms.forEach((c, j) => {
      if (!/^(окт|ноя|дек)\.26$|^янв\.27$/.test(txt(c.html))) throw new Error('ряд 1 не месяц: ' + txt(c.html));
      if (attr(c.attrs, 'colspan') !== '4') throw new Error(txt(c.html) + ': colspan=' + attr(c.attrs, 'colspan') + ' ≠ 4');
      if (j > 0 && !/gsep/.test(c.attrs)) throw new Error(txt(c.html) + ': нет разделителя блока месяцев');
    });
    const fields = ['Год ФП', 'Оперативный ФП', 'Изм от Года', 'Изм от «19.11»'];
    const mid = cellsOf(rows[1]);
    if (mid.length !== 4 * ms.length) throw new Error('ряд 2: ' + mid.length + ' клеток ≠ 4×' + ms.length);
    ms.forEach((mo, j) => fields.forEach((f, k) => {
      const c = mid[j * 4 + k];
      if (txt(c.html).indexOf(f) !== 0) throw new Error('ряд 2[' + (j * 4 + k) + ']: ' + txt(c.html));
      const want = k > 0 || j > 0;
      if (want !== /gsep/.test(c.attrs)) throw new Error(f + ' (' + txt(mo.html) + '): разделитель ' + (want ? 'нет' : 'лишний'));
    }));
    const body = t.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
    const row = body.match(/<tr><td class="l rsep">[\s\S]*?<\/tr>/)[0];
    if (gsepCount(row) !== 4 * ms.length - 1) throw new Error('строка данных: gsep=' + gsepCount(row) + ' ≠ ' + (4 * ms.length - 1));
    const itogo = body.match(/<tr class="sumrow">[\s\S]*?<\/tr>/)[0];
    if (gsepCount(itogo) !== 4 * ms.length - 1) throw new Error('ИТОГО: gsep=' + gsepCount(itogo) + ' ≠ ' + (4 * ms.length - 1));
    if (!/>ИТОГО</.test(itogo)) throw new Error('нет строки ИТОГО');
    if (/золото, 5 групп/.test(itogo)) throw new Error('комментарий в ИТОГО остался');
  });
  step('тултипы «Изм от "дата"»: строки направлений + переносы (группы И ИТОГО; итерация 7)', () => {
    fire({ 'data-act': 'msel', 'data-m': '2' });            /* показать дек: c1 и исходящий t2 */
    fire({ 'data-act': 'msel', 'data-m': '1' });            /* показать ноя: исходящий t1 виден в данных до отката — не выводится (отменён) */
    const h = pageHtml();
    if (h.indexOf('−12кг Клиенты Сетевики (') < 0) throw new Error('нет строки «−12кг Клиенты Сетевики (…)» — заявки по направлениям (возвращены итерацией 7)');
    if (h.indexOf('−40кг Перенос (') < 0) throw new Error('нет исходящего «−40кг Перенос (…)»');
    if (h.indexOf('+40кг Перенос (') < 0) throw new Error('нет приходящего «+40кг Перенос (…)»');
    if (h.indexOf('+8,5кг Розница (') < 0) throw new Error('нет «+8,5кг Розница (…)» — компактный кг с 1 знаком');
    if (h.indexOf('data-jtip="itogo"') < 0) throw new Error('нет тултипа ИТОГО');
    if (h.indexOf('data-jtip="c2c"') < 0) throw new Error('нет тултипов групп');
    if (h.indexOf('Перенос ()') >= 0) throw new Error('перенос без комментария выводится');
  });
  step('тултип «Изм от "дата"» без служебной подписи (итерация 7): в jtip только строки', () => {
    els['#jtip'] = Object.assign(fakeEl('div'), { id: 'jtip' }); /* в DOM прототипа — статичный <div id="jtip"> */
    fire({ 'data-jtip': 'c2c', 'data-jtxt': '−12кг Клиенты Сетевики (тест)\n−40кг Перенос (тест)' }, 'mouseover');
    const tip = els['#jtip'].innerHTML || '';
    if (tip.indexOf('−12кг Клиенты Сетевики (тест)') < 0) throw new Error('строки не попали в тултип');
    if (tip.indexOf('jt-h') >= 0) throw new Error('в тултипе остался заголовок jt-h');
    if (tip.indexOf('jt-o') >= 0) throw new Error('в тултипе осталась нижняя служебная подпись jt-o');
    if (/строки:|не выводится|по комментариям/.test(tip)) throw new Error('в тултипе остался поясняющий текст');
    fire({ 'data-jtip': 'itogo', 'data-m': '2', 'data-jtxt': '−12кг Клиенты Сетевики (тест)\n−40кг Перенос (тест)' }, 'mouseover');
    const tip2 = els['#jtip'].innerHTML || '';
    if (tip2.indexOf('−40кг Перенос (тест)') < 0) throw new Error('ИТОГО: строки не попали в тултип');
    if (tip2.indexOf('jt-h') >= 0 || tip2.indexOf('jt-o') >= 0) throw new Error('ИТОГО: в тултипе осталась подпись/заголовок');
  });
  /* --- 034: тройка «Базис / Версия / Слепок» + stale-обновление слепка
     (036/П.1: ось одна; до блока 032: бут-состояние детерминировано — v4 под
     эталоном v3, слепок #412; блок 032 после него повторяет цикл 409 на
     применённых операндах — applyFresh409 идемпотентен). --- */
  step('034/П.1 → 035/П.6: тулбар — тройка полей «Базис/Версия/Слепок»: подписи-серым, компактные метки, точки-статусы, «— новая»', () => {
    const h = pageHtml();
    if (h.indexOf('flabel">Базис') < 0) throw new Error('нет поля «Базис» (подпись-серым)');
    if (h.indexOf('flabel">Версия') < 0) throw new Error('нет поля «Версия»');
    if (h.indexOf('flabel">Слепок') < 0) throw new Error('нет поля «Слепок»');
    if (h.indexOf('data-chg="version"') < 0) throw new Error('нет селекта «Версия»');
    if (h.indexOf('data-chg="snap"') < 0) throw new Error('нет селекта «Слепок»');
    if (h.indexOf('— новая (чистый лист)') < 0) throw new Error('нет строки «— новая (чистый лист)» первой');
    if (h.indexOf('v4 ⬡') < 0) throw new Error('нет версии под базисом с точкой черновика (v4 ⬡, компакт — 035/П.6)');
    if (h.indexOf('#412 · 17.11 09:40 ●') < 0) throw new Error('слепок без даты+времени или точки «есть план» ●');
    if (h.indexOf('базис: v3') < 0) throw new Error('чип шапки не «базис: v3» (терминология 034)');
  });
  step('034/П.1: смена базиса v2 — «Версия» без сохранённых (только «— новая»); возврат v3 — v4', () => {
    fireChange({ 'data-chg': 'basis' }, 'v2');
    let h = pageHtml();
    if (h.indexOf('<option value="v2" selected>') < 0) throw new Error('селект базиса не на v2');
    if (h.indexOf('v4 · 17.11 · сл.412') >= 0) throw new Error('под эталоном v2 версии v4 быть не должно');
    if (h.indexOf('<option value="new" class="newopt" selected') < 0) throw new Error('«— новая» не выбрана по дефолту под v2');
    fireChange({ 'data-chg': 'basis' }, 'v3');
    h = pageHtml();
    if (h.indexOf('v4 ⬡') < 0) throw new Error('после возврата v3 версии v4 нет в списке');
  });
  step('034/П.3 → 036/П.1: stale-409 — заголовок «свежий слепок», строка «Слепок» (оси версии нет), кнопка «Обновить слепок и переподтвердить»', () => {
    fire({ 'data-act': 'sc', 'data-sc': 'stale' });
    fire({ 'data-act': 'corr-form', 'data-d': 'Клиенты ОСП', 'data-g': 'Массовка', 'data-m': '2' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { id: 'corr-v', value: '7000' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { id: 'corr-b', value: 'Основание 034' });
    fire({ 'data-act': 'corr-save' });
    fire({ 'data-act': 'save' }); fire({ 'data-act': 'save-go2' });
    fire({ 'data-act': 'save-go' });
    const dlg = els['#overlays'].innerHTML;
    if (dlg.indexOf('409 · свежий слепок') < 0) throw new Error('заголовок 409 не «свежий слепок»');
    if (dlg.indexOf('<td>Версия</td>') >= 0) throw new Error('ось «Версия» ушла из 409 — строки «Версия» быть не должно (036/П.1)');
    if (dlg.indexOf('Обновить слепок и переподтвердить') < 0) throw new Error('кнопка не «Обновить слепок и переподтвердить»');
    if (dlg.indexOf('#413') < 0) throw new Error('свежий слепок #413 не назван');
  });
  step('034/П.2 → 036/П.1: «Обновить слепок и переподтвердить» — Версия остаётся v4 (не подменяется), Базис v3, слепок #413; запись доводится АВТОМАТОМ, повторного 409 нет', () => {
    fire({ 'data-act': 'stale-refresh' });
    let h = pageHtml();
    if (h.indexOf('<option value="v3" selected>') < 0) throw new Error('Базис (эталон) переключился — должен остаться v3');
    if (h.indexOf('слепок #413') < 0) throw new Error('слепок не переключён на #413');
    if (h.indexOf('слепок обновился') >= 0) throw new Error('стале-баннер не погас (операнд применён)');
    /* 036/П.1: версия НЕ подменена — автоматическая запись идёт от ВЫБРАННОЙ
       v4: новая версия v5 («План сохранён: версия v5.») — без ручного повтора
       и без нового 409 (оси «Версия» в 409 больше нет). */
    if (h.indexOf('План сохранён: версия v5.') < 0) throw new Error('036/П.1: запись не доведена автоматом от выбранной v4 (нет «План сохранён: версия v5.»)');
    if (els['#overlays'].innerHTML.indexOf('409') >= 0) throw new Error('повторный 409 — цикл не разомкнут');
    if (h.indexOf('value="v5" selected') < 0) throw new Error('записанная от v4 версия v5 не показана селектом «Версия»');
    fire({ 'data-act': 'closesaved' });
  });
  /* --- 035: модель «эталон — цепочка — факт» (решения владельца 16.12):
     шапка одной строкой, список базисов — только эталоны, дефолты/чистый
     старт, флоу «Сохранить» 2 клика, stale доводит запись автоматом.
     Начало — сброс демо-панели: ось версий и селекты тройки возвращаются к
     бут-состоянию (сценарии 034 дописали v5/v6 сверху). --- */
  step('035/П.6: шапка одной строкой — селекты окна свёрнуты в ‹ › + микро-селект «3/4», тройка компактна, бейдж «Корректировка №4», «есть свежее» — точка у «Слепка»', () => {
    fire({ 'data-act': 'sc', 'data-sc': 'reset' });
    const h = pageHtml();
    if ((h.match(/data-act="wshift"/g) || []).length !== 2) throw new Error('нет стрелок окна ‹ › (сдвиг старта)');
    if (h.indexOf('class="wmicro"') < 0) throw new Error('нет микро-селекта горизонта «3/4»');
    if (h.indexOf('data-chg="start"') >= 0) throw new Error('селект старта окна не свёрнут в стрелки ‹ ›');
    if (h.indexOf('v3 · файл') < 0) throw new Error('базис — не компактная метка файлового эталона («v3 · файл»)');
    if (h.indexOf('v4 ⬡') < 0) throw new Error('версия — не компактная метка «v4 ⬡»');
    if (h.indexOf('Корректировка №4') < 0) throw new Error('нет бейджа режима «Корректировка №4» (производная базис × версия)');
    if (h.indexOf('class="fdot"') < 0) throw new Error('«есть свежее» — не точка у «Слепка» (fdot, 035/П.6)');
    if (h.indexOf('✕') < 0) throw new Error('«Отменить черновики» — не глиф ✕ (036/П.2 REQ-4г; текст только у «Сохранить»)');
  });
  step('035/П.1: список «Базис» — только ЭТАЛОНЫ: файловые v3/v2 («· файл»), черновик v4 скрыт', () => {
    const h = pageHtml();
    const m = h.match(/<select data-chg="basis"[^>]*>([\s\S]*?)<\/select>/);
    if (!m) throw new Error('нет селекта «Базис»');
    if (m[1].indexOf('value="v4"') >= 0) throw new Error('черновик v4 показан в списке базисов (дефект 7)');
    if (m[1].indexOf('value="v3"') < 0 || m[1].indexOf('value="v2"') < 0) throw new Error('файловые эталоны v3/v2 не в списке базисов');
  });
  step('035/П.2: смена базиса — чистый старт (черновики гасятся, «Версия» = последняя под базисом — «Корректировка №4»); «— новая» — чистый лист', () => {
    fire({ 'data-act': 'corr-form', 'data-d': 'Клиенты ОСП', 'data-g': 'Массовка', 'data-m': '2' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { id: 'corr-v', value: '7000' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { id: 'corr-b', value: 'Основание 035' });
    fire({ 'data-act': 'corr-save' });
    let h = pageHtml();
    if (h.indexOf('Сохранить <span class="badge-n">1</span>') < 0) throw new Error('черновик не создан (нет бейджа «Сохранить 1»)');
    fireChange({ 'data-chg': 'basis' }, 'v2');
    h = pageHtml();
    if (h.indexOf('Сохранить <span class="badge-n">1</span>') >= 0) throw new Error('смена базиса НЕ погасила черновики (чистый старт)');
    if (h.indexOf('Новый план') < 0) throw new Error('под v2 (версий нет) режим не «Новый план»');
    if (h.indexOf('<option value="new" class="newopt" selected') < 0) throw new Error('«— новая» не выбрана по дефолту под v2');
    fireChange({ 'data-chg': 'basis' }, 'v3');
    h = pageHtml();
    if (h.indexOf('value="v4" selected') < 0) throw new Error('возврат v3: «Версия» не на последней версии под базисом (v4)');
    if (h.indexOf('Корректировка №4') < 0) throw new Error('возврат v3: режим не «Корректировка №4» (дефолт-правило П.2)');
    /* черновик поверх корректировки — «— новая» гасит (чистый лист, дефект 3c) */
    fire({ 'data-act': 'corr-form', 'data-d': 'Клиенты ОСП', 'data-g': 'Массовка', 'data-m': '2' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { id: 'corr-v', value: '7000' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { id: 'corr-b', value: 'Основание 035 (чистый лист)' });
    fire({ 'data-act': 'corr-save' });
    fireChange({ 'data-chg': 'version' }, 'new');
    h = pageHtml();
    if (h.indexOf('Сохранить <span class="badge-n">1</span>') >= 0) throw new Error('«— новая» НЕ погасила черновики (чистый лист)');
    if (h.indexOf('Новый план') < 0) throw new Error('«— новая» не перевела режим в «Новый план»');
  });
  step('035/П.5 → 036/П.1: stale-409 несёт ОДНУ ось (слепок); «Обновить слепок и переподтвердить» применяет её и доводит запись до конца АВТОМАТОМ (один цикл, без ручного повтора)', () => {
    fire({ 'data-act': 'sc', 'data-sc': 'stale' });
    fire({ 'data-act': 'corr-form', 'data-d': 'Клиенты ОСП', 'data-g': 'Массовка', 'data-m': '2' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { id: 'corr-v', value: '7000' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { id: 'corr-b', value: 'Основание 035-stale' });
    fire({ 'data-act': 'corr-save' });
    fire({ 'data-act': 'save' });
    fire({ 'data-act': 'save-go' });
    const dlg = els['#overlays'].innerHTML;
    if (dlg.indexOf('409') < 0) throw new Error('нет stale-409');
    if (dlg.indexOf('<td>Слепок</td>') < 0) throw new Error('409 не называет слепок (ось факта)');
    if (dlg.indexOf('<td>Версия</td>') >= 0) throw new Error('ось «Версия» ушла из 409 (036/П.1) — строки «Версия» быть не должно');
    fire({ 'data-act': 'stale-refresh' });
    const h = pageHtml();
    if (h.indexOf('План сохранён') < 0) throw new Error('035/П.5: запись не доведена автоматом (нет «План сохранён»)');
    if (h.indexOf('слепок #413') < 0) throw new Error('свежий слепок не применён (#413)');
    if (els['#overlays'].innerHTML.indexOf('409') >= 0) throw new Error('повторный 409 — двойной цикл не разомкнут');
    fire({ 'data-act': 'closesaved' });
  });
  step('035/П.5: флоу «Сохранить» — 2 КЛИКА: диалог сразу со снимком сверки, «Записать» пишет пачку и версию одним действием (ступени нет)', () => {
    fire({ 'data-act': 'corr-form', 'data-d': 'Клиенты ОСП', 'data-g': 'Массовка', 'data-m': '2' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { id: 'corr-v', value: '7000' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { id: 'corr-b', value: 'Основание 035-флоу' });
    fire({ 'data-act': 'corr-save' });
    fire({ 'data-act': 'save' });
    const dlg = els['#overlays'].innerHTML;
    if (dlg.indexOf('Правки к сохранению') < 0) throw new Error('диалог не открыт сразу со снимком сверки');
    if (dlg.indexOf('Перейти к подтверждению') >= 0) throw new Error('ступень «перейти к подтверждению» не убрана (П.5)');
    if (dlg.indexOf('Шаг 1 из 2') >= 0 || dlg.indexOf('Шаг 2 из 2') >= 0) throw new Error('диалог остался двухшаговым');
    if (dlg.indexOf('data-act="save-go"') < 0) throw new Error('нет кнопки «Записать»');
    fire({ 'data-act': 'save-go' });
    const h = pageHtml();
    if (h.indexOf('План сохранён') < 0) throw new Error('«Записать» не записал пачку+версию (нет «План сохранён»)');
    fire({ 'data-act': 'closesaved' });
  });
  /* --- 032: stale/конфликт — ПОСЛЕ тултипов стр. 2: входы парные (П.2), блок
     stale уводит слепок на #413 — сид-правки пары (v3 × #412) уходят из
     витрины (канон сервера: смена слепка — чистый старт), регрессия тултипов
     итерации 7 проверяется на бут-паре до него. --- */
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
  /* 032/П.4 (review кр.1 should_fix) → 035/П.5: «Обновить и переподтвердить»
     ПРИМЕНЯЕТ свежие операнды (аналог web applyFreshOperands + reload) и
     035: ДОИСПОЛНЯЕТ запись автоматом — баннер «План сохранён» без ручного
     повтора и без нового 409 (цикл «подтверждение на устаревших операндах»
     разомкнут; слепок #413 применён к витрине). */
  step('032/П.4 → 035/П.5: после «Обновить и переподтвердить» — свежий слепок применён, запись доведена АВТОМАТОМ (без ручного повтора и нового 409)', () => {
    const h0 = pageHtml();
    if (h0.indexOf('слепок #413 от 19.11 08:15') < 0) throw new Error('свежий слепок #413 не применён к витрине');
    if (h0.indexOf('План сохранён') < 0) throw new Error('035/П.5: запись не доведена автоматом (нет «План сохранён»)');
    /* черновик поверх обновления (как в бою: правки живы после 409), с основанием —
       запись от свежих операндов проходит без 409 */
    fire({ 'data-act': 'corr-form', 'data-d': 'Клиенты ОСП', 'data-g': 'Массовка', 'data-m': '2' });
    els['#corr-v'] = Object.assign(fakeEl('input'), { id: 'corr-v', value: '7000' });
    els['#corr-b'] = Object.assign(fakeEl('textarea'), { id: 'corr-b', value: 'Черновик поверх обновления (демо 032/П.4)' });
    fire({ 'data-act': 'corr-save' });
    fire({ 'data-act': 'save' });
    fire({ 'data-act': 'save-go' });
    const h = pageHtml();
    if (h.indexOf('План сохранён') < 0) throw new Error('повторное сохранение не прошло (нет баннера «План сохранён»)');
    if (els['#overlays'].innerHTML.indexOf('409') >= 0) throw new Error('повторный 409 — цикл не разомкнут');
    fire({ 'data-act': 'closesaved' });
  });
  step('конфликт + новая пачка', () => { fire({ 'data-act': 'sc', 'data-sc': 'conflict' }); fire({ 'data-act': 'save' }); fire({ 'data-act': 'save-go' }); fire({ 'data-act': 'conflict-retry' }); });
  /* --- 032/П.3 (review кр.1 should_fix): кликовая обвязка индикатора
     «несохранённое формирование» — кнопка на чужой паре (данные сценария
     unsaved: правка пары v2 × #407), витрина своей пары её НЕ показывает
     (scoped-выдача П.2), переход одним кликом переключает селекты
     базиса/слепка и входы пары видны; индикатор погас (пара стала текущей).
     До empty/error/big: их retry уводит экран в скелет загрузки (450 мс) —
     проверяем на живом рендере. --- */
  step('032/П.3: индикатор несохранённого формирования — кнопка ведёт к ЧУЖОЙ паре', () => {
    fire({ 'data-act': 'tab', 'data-tab': 'plan' });
    fire({ 'data-act': 'sc', 'data-sc': 'unsaved' });
    const h = pageHtml();
    if (h.indexOf('data-act="jump"') < 0) throw new Error('нет кнопки-индикатора (data-act="jump") в тулбаре');
    /* 034/П.4: маркер — точка у поля «Версия» (usdot), пара названа в тултипе. */
    if (h.indexOf('class="usdot"') < 0) throw new Error('маркер — не точка у «Версии» (usdot, 034/П.4)');
    if (h.indexOf('несохранённое формирование (базис v2, слепок #407)') < 0) throw new Error('тултип не называет чужую пару (v2 × #407)');
    const km = 'Корректировка объёма заказов · Розница × Цепи · Декабрь 2026 · ';
    if (h.indexOf(km + 'не задано') < 0) throw new Error('клетка правки чужой пары не пуста в витрине своей (scoped-выдача П.2)');
  });
  step('032/П.3: клик по индикатору — переход к формированию одним кликом (селекты, входы пары)', () => {
    fire({ 'data-act': 'jump' });
    const h = pageHtml();
    if (h.indexOf('<option value="v2" selected>') < 0) throw new Error('селект базиса не переключился на v2');
    if (h.indexOf('слепок #407') < 0) throw new Error('слепок не переключился на #407');
    if (h.indexOf('data-act="jump"') >= 0) throw new Error('индикатор не погас после перехода (пара стала текущей)');
    const km = 'Корректировка объёма заказов · Розница × Цепи · Декабрь 2026 · ';
    if (h.indexOf(km + fmtN(9000) + ' г') < 0) throw new Error('входы пары не показаны после перехода (правка 9 000,00)');
  });
  /* --- 036 (волна приёмки 035): REQ-5 нулевые черновики, REQ-4г/д косметика
     тулбара, REQ-3 точка «есть свежая версия». Пара v2 × #407 (переход
     индикатором) несет сохранённую правку 9 000 — материал «вернул как было».
     --- */
  step('036/П.3 (REQ-5): «правка → вернул как было» — черновик гасится, счётчик 0, «Сохранить» неактивна', () => {
    fire({ 'data-act': 'corr', 'data-d': 'Розница', 'data-g': 'Цепи', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '12000' });
    fireKeyEl(els['#inline-inp'], 'Enter');
    let h = pageHtml();
    if (h.indexOf('Сохранить <span class="badge-n">1</span>') < 0) throw new Error('черновик не создан (нет бейджа «Сохранить 1»)');
    if (h.indexOf('data-jtip="corr" data-d="Розница"') < 0) throw new Error('нет маркера черновика у клетки');
    /* вернул как было: 9 000 = сохранённому значению клетки пары — черновик
       НЕ кладётся (гасится), записи нет */
    fire({ 'data-act': 'corr', 'data-d': 'Розница', 'data-g': 'Цепи', 'data-m': '2' });
    els['#inline-inp'] = Object.assign(fakeEl('input'), { id: 'inline-inp', value: '9000' });
    fireKeyEl(els['#inline-inp'], 'Enter');
    h = pageHtml();
    if (h.indexOf('Сохранить <span class="badge-n">0</span>') < 0) throw new Error('нулевая правка не погашена (бейдж не «Сохранить 0»)');
    if (h.indexOf('data-act="save" disabled') < 0) throw new Error('«Сохранить» активна при нуле черновиков (пустая версия пишется)');
    if (h.indexOf('data-jtip="corr" data-d="Розница"') >= 0) throw new Error('маркер черновика не погас');
  });
  step('036/П.2 (REQ-4г/д): «Отменить» — ✕ КРАСНАЯ (btn-danger); тултип точки свежести — «Есть свежий слепок»', () => {
    const h = pageHtml();
    if (h.indexOf('class="btn btn-danger" data-act="resetdrafts"') < 0) throw new Error('«Отменить» — не красная (btn-danger, REQ-4г)');
    if (h.indexOf('aria-label="Отменить черновики">✕</button>') < 0) throw new Error('«Отменить» — не глиф ✕ (REQ-4г)');
    if (h.indexOf('Отменить черновики (✕): несохранённые правки экрана — удалить') < 0) throw new Error('тултип «Отменить» не по REQ-4г');
    if (h.indexOf('data-tip="Есть свежий слепок"') < 0) throw new Error('тултип точки свежести слепка не «Есть свежий слепок» (REQ-4д)');
  });
  step('036/П.2 (REQ-3): точка «Есть свежая версия» у «Версии» при НЕпоследней; гаснет на последней и «— новая»', () => {
    fireChange({ 'data-chg': 'basis' }, 'v3');
    let h = pageHtml();
    const m = h.match(/<select data-chg="version"[\s\S]*?<\/select>/);
    if (!m) throw new Error('нет селекта «Версия»');
    const vals = [...m[0].matchAll(/<option value="([^"]+)"/g)].map(x => x[1]);
    if (vals.length < 3) throw new Error('под базисом v3 меньше двух версий — нечего сравнивать: ' + vals.join(','));
    if (h.indexOf('data-tip="Есть свежая версия"') >= 0) throw new Error('точка горит на последней версии (дефолт) — быть не должно');
    fireChange({ 'data-chg': 'version' }, vals[vals.length - 1]);
    h = pageHtml();
    if (h.indexOf('class="fdot" data-tip="Есть свежая версия"') < 0) throw new Error('нет точки «Есть свежая версия» при не-последней версии');
    if (h.indexOf('aria-label="Есть свежая версия"') < 0) throw new Error('нет aria-label точки «Есть свежая версия»');
    fireChange({ 'data-chg': 'version' }, vals[1]);
    h = pageHtml();
    if (h.indexOf('data-tip="Есть свежая версия"') >= 0) throw new Error('точка не погасла на последней версии');
    fireChange({ 'data-chg': 'version' }, 'new');
    h = pageHtml();
    if (h.indexOf('data-tip="Есть свежая версия"') >= 0) throw new Error('точка не погасла на «— новая»');
  });
  step('empty-сценарий', () => fire({ 'data-act': 'sc', 'data-sc': 'empty' }));
  step('error-сценарий + повтор', () => { fire({ 'data-act': 'sc', 'data-sc': 'error' }); fire({ 'data-act': 'retry' }); });
  step('большой объём ×5', () => fire({ 'data-act': 'sc', 'data-sc': 'big' }));
  step('сброс прототипа', () => fire({ 'data-act': 'sc', 'data-sc': 'reset' }));
  console.log('ui-runtime:', steps, 'steps, fails:', fails, ', exit', process.exitCode || 0);
}, 700);
