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
// basis записи = эталону сравнения); applyFreshVersion — stale-409 «свежий
// слепок» применяет ТОЛЬКО ось слепка (036/П.1: «Версия» (родитель записи) —
// выбор пользователя, не подменяется); Базиса (эталона) в выборе НЕТ —
// автоподменить его физически нельзя (живой дефект 15.12: запись v28 понесла
// basis 27 при выбранном v26, «создалась версия базиса»).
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
if (applied34.version !== 'v4' || applied34.snap !== 413) freshOk = false;   // 036/П.1: только слепок — версия не подменяется
if ('basis' in applied34) freshOk = false;                                   // эталона в выборе нет — подменить нельзя
if (D.applyFreshVersion({ version: 'v4', snap: 412 }, { version: 'v5' }).snap !== 412) freshOk = false;   // слепка в ответе нет — не применяется
if (D.applyFreshVersion({ version: 'v4', snap: 412 }, null).version !== 'v4') freshOk = false;   // ответа нет — выбор прежний
if (D.applyFreshVersion({ version: 'v4', snap: 412 }, {}).snap !== 412) freshOk = false;         // чужеродная форма — не применяется
console.log('applyFreshVersion (036/П.1): СЛЕПОК переключается, Версия остаётся, Базиса в выборе НЕТ — ' + (freshOk ? 'ok' : 'FAIL'));
if (!freshOk) { console.error('FAIL: applyFreshVersion сломал выбор или внёс эталон'); process.exit(1); }

// 035/П.1 (модель «эталон — цепочка — факт», решения владельца 16.12):
// basisOptions — список «Базис» ТОЛЬКО эталоны: согласованные записи (⬤) +
// файловые планы (заголовка экранной записи нет — «эталоны по построению»);
// черновики скрыты (доступны как «Версия» под своим базисом — дефект 7:
// записанная версия «создала новый базис»). Дефолт — последний согласованный
// ПО ВСЕЙ оси, не в пределах топ-5 (дефект 8: согласованный эталон выпал из
// топ-5 свежими записями, дефолт «не нашёлся»), дописывается в выдачу;
// согласованных нет — последний файловый (web-аналоги: сервер _default_basis
// + дописывание в release_plan).
const axis35 = [
  { v: 'v4', basis: 'v3', status: 'draft' },
  { v: 'v3', basis: null, status: null },
  { v: 'v2', basis: null, status: null }
];
const bo35 = D.basisOptions(axis35, 5);
let basisOk = true;
if (bo35.list.length !== 2 || bo35.list.some(function(x){ return x.v === 'v4'; })) basisOk = false;  // черновик скрыт
if (!bo35.def || bo35.def.v !== 'v3') basisOk = false;                                              // согласованных нет — последний файловый
const axisTop = [
  { v: 'v10', basis: null, status: null }, { v: 'v9', basis: null, status: null },
  { v: 'v8', basis: null, status: null }, { v: 'v7', basis: null, status: null },
  { v: 'v6', basis: null, status: null },
  { v: 'v5', basis: 'v3', status: 'agreed' },   // согласованный ВНЕ топ-5
  { v: 'v4', basis: 'v3', status: 'draft' }
];
const boTop = D.basisOptions(axisTop, 5);
if (!boTop.def || boTop.def.v !== 'v5') basisOk = false;                 // дефолт — последний согласованный всей оси
if (!boTop.list.some(function(x){ return x.v === 'v5'; })) basisOk = false;  // дефолт дописан в выдачу (вне топ-5)
if (boTop.list.some(function(x){ return x.v === 'v4'; })) basisOk = false;   // черновик скрыт и тут
console.log('basisOptions (035/П.1): только согласованные+файловые, черновик скрыт; дефолт — последний согласованный всей оси (вне топ-5) — ' + (basisOk ? 'ok' : 'FAIL'));
if (!basisOk) { console.error('FAIL: basisOptions отдал не эталоны или потерял дефолт вне топ-5'); process.exit(1); }

// 035/П.3: modeOf — режим записи = производная (базис, ВЕРСИЯ), слепок НЕ
// участвует (строгость v8 «слепок = основе версии → корректировка» снята
// решением 16.12): экранная запись (несёт plan_identity) → «Корректировка №X»
// (запись — новая версия цепочки того же плана), «— новая»/файловая → «Новый
// план» (web-аналог: modeOfVersion).
let modeOk = true;
if (!D.modeOf({ v: 'v4', basis: 'v3', status: 'draft' }).isCorrection) modeOk = false;
if (D.modeOf({ v: 'v4', basis: 'v3', status: 'draft' }).text !== 'Корректировка №4') modeOk = false;
if (D.modeOf(null).isCorrection || D.modeOf(null).text !== 'Новый план') modeOk = false;          // «— новая»
if (D.modeOf({ v: 'v3', basis: null, status: null }).isCorrection) modeOk = false;                // файловая — без identity
console.log('modeOf (035/П.3): режим = (базис, версия) — слепок не участвует; identity → «Корректировка №X» — ' + (modeOk ? 'ok' : 'FAIL'));
if (!modeOk) { console.error('FAIL: modeOf не развёл режим по (базис, версия)'); process.exit(1); }

// 035/П.2/П.4: versionScope — параметры среза снимка по селекту «Версии»:
// выбранная версия → scoped-выдача ЕЁ входов (version_batch_id), «— новая» →
// ЧИСТЫЙ ЛИСТ (version_is_new), дефолт (селект не трогали) — пусто: сервер
// сам берёт «последнюю сохранённую под базисом» (web-аналог:
// versionScopeParams).
let scopeOk = true;
if (JSON.stringify(D.versionScope(true, 'v4')) !== '{"version_batch_id":"v4"}') scopeOk = false;
if (JSON.stringify(D.versionScope(true, null)) !== '{"version_is_new":true}') scopeOk = false;
if (JSON.stringify(D.versionScope(false, 'v4')) !== '{}' || JSON.stringify(D.versionScope(false, null)) !== '{}') scopeOk = false;
console.log('versionScope (035/П.2/П.4): выбранная → version_batch_id; «— новая» → version_is_new; дефолт → пусто — ' + (scopeOk ? 'ok' : 'FAIL'));
if (!scopeOk) { console.error('FAIL: versionScope неверно отображает селект «Версии»'); process.exit(1); }

// 035/П.4 → 036/П.1: parentForNew — родитель записи («поверх чего пишем»;
// оси свежести у родителя больше нет — выбранная версия не обязана быть
// последней): выбранная «Версия»; у «— новой» — последний батч ЦЕПОЧКИ под
// базисом, при её отсутствии — свежий эталон оси (web-аналог:
// parentForNewVersion).
let parOk = true;
if (D.parentForNew('v4', null, axis35) !== 'v4') parOk = false;                       // выбранная версия
if (D.parentForNew(null, [{ v: 'v4' }], axis35) !== 'v4') parOk = false;              // «— новая» → цепочка под базисом
if (D.parentForNew(null, [], axis35) !== 'v3') parOk = false;                         // цепочки нет → эталон оси (первый список базисов)
console.log('parentForNew (035/П.4): версия; «— новая» — цепочка под базисом, затем эталон оси — ' + (parOk ? 'ok' : 'FAIL'));
if (!parOk) { console.error('FAIL: parentForNew неверно выбирает родителя записи'); process.exit(1); }

// 036/П.2 (REQ-3): мягкая точка «есть свежая версия» у поля «Версия» — под
// эталоном есть версии свежее выбранной (список свежими сверху; web-аналог
// versionHasFresher сравнивает loaded_at, в демо-данных позиция эквивалентна).
// Индикатор, не блокер: выбор версии — решение пользователя (036/П.1),
// точка ничего не переключает; «— новая», пустой список и выбранная вне
// списка (запись под чужим базисом) — точки нет.
const under36 = [
  { v: 'v6', basis: 'v3', status: 'draft' },
  { v: 'v5', basis: 'v3', status: 'draft' },
  { v: 'v4', basis: 'v3', status: 'draft' }
];
let vFreshOk = true;
if (!D.versionHasFresher(under36, 'v4')) vFreshOk = false;   // выбрана НЕ последняя — есть свежие (v6/v5)
if (!D.versionHasFresher(under36, 'v5')) vFreshOk = false;    // v5 — не первая (v6 свежее) → точка есть
if (D.versionHasFresher(under36, 'v6')) vFreshOk = false;    // последняя — точки нет
if (D.versionHasFresher(under36, null)) vFreshOk = false;    // «— новая» — не сравнивать
if (D.versionHasFresher([], 'v4')) vFreshOk = false;         // пустой список
if (D.versionHasFresher(under36, 'v9')) vFreshOk = false;    // вне списка (чужой базис) — не сравнивать
console.log('versionHasFresher (036/П.2): свежее выбранной есть → точка; последняя/новая/вне списка → нет — ' + (vFreshOk ? 'ok' : 'FAIL'));
if (!vFreshOk) { console.error('FAIL: versionHasFresher неверно определяет «есть свежая версия»'); process.exit(1); }
console.log('PASS');
