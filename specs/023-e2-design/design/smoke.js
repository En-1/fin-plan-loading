// Смоук слоя данных прототипа 023-и7: формулы ФД §4 (вкл. M0+M1, ручные замки) на фикстурах
// + итерация 5: редактор переноса «база ± плановый запуск» (итог-абсолют, ⟲ — остаток
// заявки), компактный кг-формат и строки тултипов «Изм от "дата"» (cmpTipData).
// Итерация 7 (исправление итерации 6, 24.11): строки тултипов — изменения по направлениям
// (заявки) + переносы с комментарием, состав итерации 5 п.(а)–(б) возвращён; служебная
// подпись-пояснение тултипа — UI-слой, убрана там.
// Запуск: node specs/023-e2-design/design/smoke.js
'use strict';
const fs = require('fs');
const path = require('path');
const html = fs.readFileSync(path.join(__dirname, 'prototype.html'), 'utf8');
const m = html.match(/\/\*@@DATA_START@@\*\/([\s\S]*?)\/\*@@DATA_END@@\*\//);
if (!m) { console.error('FAIL: маркеры слоя данных не найдены'); process.exit(1); }
const src = m[1];
(0, eval)(src); // слой данных выставляет globalThis.FPDATA
const D = globalThis.FPDATA;
if (!D) { console.error('FAIL: FPDATA не выставлен'); process.exit(1); }

const t = D.selfTest();
console.log('=== смоук слоя данных (023 Э2-Д итерация 7) ===');
console.log('ok:', t.ok, ' fail:', t.fail.length);
if (t.fail.length) { t.fail.forEach(f => console.log('  FAIL:', f)); process.exit(1); }
console.log('рабочий пример (Бриллианты, ноябрь 2026):');
console.log('  ' + t.brillNov);
console.log('первый открытый месяц (дек):');
console.log('  ' + t.firstOpen);
console.log('кейсы фикстур: строк с недобором M0 (ноя): ' + t.shortNovRows + ' · строк с отрицательным ЕщеЗаяв: ' + t.negEz);
console.log('редактор переноса (итерация 5, ввод — ⋯/двойной клик с итерации 6):');
console.log('  ' + t.editorExample);
console.log('тултипы «Изм от "дата"» (строки, кг — направления + переносы):');
t.tipStrings.forEach(s => console.log('  ' + s));
console.log('балансы (месяц, Б1, Б2, Δ1, Δ2, расх):');
t.bal.forEach(b => console.log('  ' + b.key + '  ' + b.b1.toFixed(2) + '  ' + b.b2.toFixed(2) + '  ' +
  (b.d1 == null ? '—' : b.d1.toFixed(2)) + '  ' + (b.d2 == null ? '—' : b.d2.toFixed(2)) + '  ' + (b.div == null ? '—' : b.div.toFixed(2))));

// доп. проверка правдоподобия чисел (граммы, 2 знака, десятки тысяч–сотни тысяч)
const fx = D.buildFixture(1);
let min = Infinity, max = -Infinity, bad2 = 0;
fx.dirs.forEach(d => d.rows.concat(d.silverRows).forEach(r => r.planPrev.forEach(v => {
  min = Math.min(min, v); max = Math.max(max, v);
  if (Math.abs(v * 100 - Math.round(v * 100)) > 1e-6) bad2++;
})));
console.log('диапазон planPrev: ' + min.toFixed(2) + ' … ' + max.toFixed(2) + ' г; дробей >2 знаков: ' + bad2);
if (bad2 > 0) { console.error('FAIL: числа не по 2 знака'); process.exit(1); }

// 032/П.2+П.3 (окно fin-plan, волна приёмки Э2-1): scopeInputs — входы
// принадлежат ФОРМИРОВАНИЮ (паре базис × слепок): scoped — только строки
// своей пары (чужая пачка с более свежей строкой того же ключа НЕ гасит
// ключ своей пары — «последняя» в пределах формирования, канон серверного
// _declared_current); unsaved — чужие пары с живыми (не вошедшими в запись
// версии, fixed) входами — источник индикатора «несохранённое
// формирование» (переход одним кликом); фиксация версией (fixed) гасит.
const pairA = { basis: 'v3', snap: 412 };
const pairB = { basis: 'v2', snap: 407 };
const inputs = [
  { key: 'K1', pair: pairA, value: 34 },                     // своя строка A
  { key: 'K2', pair: pairA, value: 40 },
  { key: 'K1', pair: pairB, value: 99, fresh: true },        // чужая БОЛЕЕ СВЕЖАЯ строка того же ключа K1
  { key: 'K3', pair: pairB, value: 12, fixed: true },        // чужая, зафиксирована версией
];
let scopedOk = true;
const sa = D.scopeInputs(inputs, pairA);
if (sa.scoped.length !== 2 || sa.scoped.some(x => x.pair.basis !== 'v3')) scopedOk = false;
const sb = D.scopeInputs(inputs, pairB);
if (sb.scoped.length !== 2 || sb.scoped.some(x => x.pair.basis !== 'v2')) scopedOk = false;
// чужая свежая строка K1 (пара B) не гасит ключ в паре A: своя строка K1=34 — на месте
// (глобальный max гасил бы ключ целиком — дефект review кр.1), у B — своя 99
if (!sa.scoped.some(x => x.key === 'K1' && x.value === 34)) scopedOk = false;
if (!sb.scoped.some(x => x.key === 'K1' && x.value === 99)) scopedOk = false;
console.log('scopeInputs (032/П.2+П.3): scoped по паре + чужая свежая строка не гасит ключ — ' + (scopedOk ? 'ok' : 'FAIL'));
if (!scopedOk) { console.error('FAIL: scopeInputs отдал не строки своей пары'); process.exit(1); }
// unsaved: чужие пары БЕЗ fixed (fixed — «вошли в запись версии»); своя пара и
// зафиксированные — не несохранённые; список уникален по паре
let unsavedOk = true;
const ua = sa.unsaved;
if (ua.length !== 1 || ua[0].basis !== 'v2' || ua[0].snap !== 407) unsavedOk = false;  // K1-чужая жива, K3 fixed — нет
const ub = sb.unsaved;
if (ub.length !== 1 || ub[0].basis !== 'v3' || ub[0].snap !== 412) unsavedOk = false;  // своя B, живые A — да
if (D.scopeInputs([{ key: 'K9', pair: pairA, value: 1 }], pairA).unsaved.length !== 0) unsavedOk = false;  // своя пара
console.log('scopeInputs (032/П.3): unsaved — чужие живые пары, fixed/своя — гаснут — ' + (unsavedOk ? 'ok' : 'FAIL'));
if (!unsavedOk) { console.error('FAIL: unsaved-список не по канону «живые чужие пары»'); process.exit(1); }

// 034/П.1/П.2 (окно fin-plan, тулбар «Базис / Версия / Слепок»):
// versionsUnderBasis — список селекта «Версия» (рабочие версии ПОД эталоном:
// basis записи = эталону сравнения); applyFreshVersion — stale-409 «свежая
// версия оси» переключает ВЕРСИЮ (родитель записи) и слепок; Базиса (эталона)
// в выборе НЕТ — автоподменить его физически нельзя (живой дефект 15.12:
// запись v28 понесла basis 27 при выбранном v26, «создалась версия базиса»).
const axis34 = [
  { v: 'v4', basis: 'v3', status: 'draft' },
  { v: 'v3', basis: null, status: null },
  { v: 'v2', basis: null, status: null },
];
let underOk = true;
if (D.versionsUnderBasis(axis34, 'v3').length !== 1 || D.versionsUnderBasis(axis34, 'v3')[0].v !== 'v4') underOk = false;
if (D.versionsUnderBasis(axis34, 'v2').length !== 0) underOk = false;
console.log('versionsUnderBasis (034/П.1): версии под эталоном (v4 под v3, v2 — пусто) — ' + (underOk ? 'ok' : 'FAIL'));
if (!underOk) { console.error('FAIL: versionsUnderBasis отдал не версии эталона'); process.exit(1); }
let freshOk = true;
const applied34 = D.applyFreshVersion({ version: 'v4', snap: 412 }, { version: 'v5', snap: 413 });
if (applied34.version !== 'v5' || applied34.snap !== 413) freshOk = false;   // оба операнда ответа применены
if ('basis' in applied34) freshOk = false;                                   // эталона в выборе нет — подменить нельзя
if (D.applyFreshVersion({ version: 'v4', snap: 412 }, null).version !== 'v4') freshOk = false;   // ответа нет — выбор прежний
if (D.applyFreshVersion({ version: 'v4', snap: 412 }, {}).snap !== 412) freshOk = false;         // чужеродная форма — не применяется
console.log('applyFreshVersion (034/П.2): Версия+слепок переключаются, Базиса в выборе НЕТ — ' + (freshOk ? 'ok' : 'FAIL'));
if (!freshOk) { console.error('FAIL: applyFreshVersion сломал выбор или внёс эталон'); process.exit(1); }
console.log('PASS');
