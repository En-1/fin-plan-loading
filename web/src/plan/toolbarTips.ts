// 038/П.6 (REQ-6): тексты тултипов тулбара витрины — ЧИСТЫЙ модуль (без JSX и
// React): Toolbar.tsx только импортирует, контракт держит toolbarTips.test.ts.
// Контракт (бриф П.6, прототип 038): «несколько слов» — каждая строка
// ≤ TIP_LINE_MAX знаков, ≤ TIP_LINES_MAX строк, ни один текст не пуст.
// Перенос строк — «\n»: CSS [data-tip]::after — white-space: pre-line (screen.css,
// раздел CSS-тултипов). Вход — опции селектов из toolbarOptions.ts.

import {
  captureIsStale,
  PLAN_STATUS_AGREED,
  STATUS_WORD,
  type CaptureOption,
  type VersionOption,
} from "./toolbarOptions.ts";

/** Потолки тултипа тулбара: 70 знаков в строке, не больше 3 строк. */
export const TIP_LINE_MAX = 70;
export const TIP_LINES_MAX = 3;

/** Точка статуса у поля «Базис»/«Версия» (и в пунктах списков): ⬤ согласован /
 *  ⬡ черновик — слово статуса + роль относительно базиса. */
export function statusDotTip(status: string): string {
  return status === PLAN_STATUS_AGREED ? "Согласован · эталон" : "Черновик · не эталон";
}

/** Точка «есть план» у поля «Слепок» (и в пунктах списка слепков). */
export const CAPTURE_PLAN_DOT_TIP = "По слепку есть план";

/** Строка данных версии: «v26 · согласован 11.12» (дата без года) /
 *  «v27 · файл» (файловый — без статуса). */
function versionLine(o: VersionOption): string {
  if (o.status == null) return `v${o.load_batch_id} · файл`;
  const day = o.when.slice(0, 5); // «дд.мм» из «дд.мм.гг»
  return `v${o.load_batch_id} · ${STATUS_WORD[o.status] ?? o.status}${day ? ` ${day}` : ""}`;
}

/** Поле «Базис»: данные выбранного базиса одной строкой; пусто — базис не выбран. */
export function basisFieldTip(o: VersionOption | undefined): string | undefined {
  return o == null || o.isNew ? undefined : versionLine(o);
}

/** Аргументы тултипа поля «Версия». */
export interface VersionTipArgs {
  /** Текст режима записи (props.modeText: «Корректировка №35» / «Новый план»). */
  modeText: string;
  modeIsCorrection: boolean;
  /** Выбрана «— новая (чистый лист)». */
  isNew: boolean;
  /** Выбранная версия (undefined — опции нет). */
  version: VersionOption | undefined;
}

/** Поле «Версия»: строка 1 — режим записи (для «— новая» — её строка списка),
 *  строка 2 — что сделает «Сохранить», строка 3 — данные выбранной версии
 *  (для «— новой» — нет). Режим виден и голубым фоном поля (класс corr). */
export function versionFieldTip(args: VersionTipArgs): string {
  const lines = [args.isNew ? "— новая (чистый лист)" : args.modeText];
  lines.push(
    args.isNew || !args.modeIsCorrection
      ? "«Сохранить» создаст новый план"
      : "«Сохранить» — новая версия того же плана",
  );
  if (!args.isNew && args.version != null) lines.push(versionLine(args.version));
  return lines.join("\n");
}

/** Поле «Слепок»: «Слепок #66 · 24.12 06:03 · срез факта»; выбранный —
 *  последний в списке → второй строкой «Последний по умолчанию». */
export function captureFieldTip(
  o: CaptureOption | undefined,
  captures: { capture_id: number }[],
): string | undefined {
  if (o == null) return undefined;
  const lines = [`Слепок #${o.capture_id} · ${o.label} · срез факта`];
  if (!captureIsStale(captures, o.capture_id)) lines.push("Последний по умолчанию");
  return lines.join("\n");
}

/** Стрелки окна (035/П.6). */
export const WINDOW_EARLIER_TIP = "Сдвинуть окно на месяц раньше";
export const WINDOW_LATER_TIP = "Сдвинуть окно на месяц позже";

/** «Шаблон» (Р.5: глиф без подписи, название — в тултипе). */
export const TEMPLATE_TIP = "Шаблон с базисом — заполнить и загрузить в «Загрузке плана»";

/** «Excel» (035/П.6: «что видно — то выгружается»; 038/П.5 — блок «Выпуск»). */
export const EXCEL_TIP = "Выгрузка экрана: что видно — то выгружается\nБлок «Выпуск» — по кнопке показа";

/** Кнопки-иконки (И.11: название — тултипом и aria-label). */
export const APPROVE_TIP = "Согласовать черновик · версия станет эталоном";
export const RESET_TIP = "Отменить несохранённые правки";

/** «Сохранить»: число несохранённых черновиков повторяют бейдж, тултип и aria-label. */
export function saveTip(draftCount: number): string {
  return `Сохранить · черновиков: ${draftCount}`;
}

/** Мягкие индикаторы-точки у полей (036/П.2, 032/П.3, 035/П.6). */
export const FRESH_VERSION_TIP = "Есть свежая версия";
export const FRESH_CAPTURE_TIP = "Есть свежий слепок";
export const UNSAVED_FORMATION_TIP = "Несохранённое формирование — клик выставляет пару базис + слепок";

/** Чипы месяцев: имя (показ/скрытие колонок) и замок (открыт/закрыт для ввода). */
export function monthChipTip(selected: boolean): string {
  return selected ? "Скрыть колонки месяца" : "Показать колонки месяца";
}

export function monthLockTip(open: boolean): string {
  return open ? "Месяц открыт для ввода — нажми, чтобы закрыть" : "Месяц закрыт для ввода — нажми, чтобы открыть";
}
