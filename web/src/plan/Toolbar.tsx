// Sticky-тулбар витрины (спека §3.2, итерация 3): ОДНА строка — сегмент страниц
// «Планирование | Сравнение итогов», селекты среза (старт/горизонт/базис), чипы
// месяцев (мультивыбор показа колонок + ручной замок 🔓/🔒), кнопки ⤓ Excel /
// «Сбросить черновики» / «Сохранить (N)». Перенос при <1280 — flex-wrap; строка
// пояснений и отдельная легенда ОТСУТСТВУЮТ (происхождение — ⓘ и «?» блоков).

import { Button, SegmentedControl, Select, type ComboboxItem } from "@mantine/core";
import { IconDownload } from "@tabler/icons-react";
import type { ReactNode } from "react";

import { addMonths, currentMonthKey, defaultWindowStart, monthMeta } from "./months";
import { captureIsStale, type CaptureOption, NEW_VERSION_VALUE, STATUS_WORD, statusDot, type VersionOption } from "./toolbarOptions";

export interface ToolbarProps {
  tab: "plan" | "cmp";
  onTabChange: (tab: "plan" | "cmp") => void;
  start: string | null; // месяц начала окна (null = по умолчанию: прошлый месяц, В1)
  onStartChange: (start: string | null) => void;
  horizon: number;
  onHorizonChange: (h: number) => void;
  /** 028/П.3: последние 5 слепков grain=summary (id, as_of, строки, план_count). */
  captures: CaptureOption[];
  captureId: number | null; // действующий слепок (snapshot.snapshot.capture_id)
  onCaptureChange: (id: number) => void;
  basisId: number | null;
  /** 034/П.1: опции «Базиса» — версии планов оси (вкл. черновики), формат
   *  vNN · дд.мм [+точка статуса] (свёрнуто) / полная строка в renderOption. */
  basisOptions: VersionOption[];
  onBasisChange: (id: number | null) => void;
  /** 034/П.1: значение селекта «Версия» — "new" («— новая») либо vNN
   *  (действующая рабочая версия под базисом: родитель записи). */
  versionValue: string;
  /** «— новая (чистый лист)» первой строкой + версии под эталоном (П.1). */
  versionOptions: VersionOption[];
  onVersionChange: (id: number | null) => void;
  /** 032/П.3: несохранённое формирование (пара базис × слепок с входами вне
   *  наборов версий) — индикатор с переходом одним кликом; null — скрыт. */
  unsavedFormation: { basis_batch_id: number; capture_id: number } | null;
  onJumpToFormation: (f: { basis_batch_id: number; capture_id: number }) => void;
  /** 028/П.5: «Корректировка: план №X (слепок N)» / «Новый план (слепок N)». */
  modeText: string;
  modeIsCorrection: boolean;
  /** 028/П.6: выбранный базис — живой черновик (кнопка «Согласовать»). */
  canApprove: boolean;
  approving?: boolean;
  onApprove: () => void;
  months: string[]; // окно
  selected: number[]; // индексы показанных месяцев
  onToggleMonth: (mi: number) => void;
  locks: boolean[];
  onToggleLock: (mi: number) => void;
  draftCount: number;
  onResetDrafts: () => void;
  onSave: () => void;
  onExport: () => void;
  /** П.4 (REQ-4, В12): скачать оперативный шаблон с меткой «Батч-основа: N» —
   *  создание базиса без ручных URL; только на стр. 1 «Планирование». */
  onDownloadBasisTemplate: () => void;
  canEdit: boolean; // витрина жива (не loading/empty/error)
  saving?: boolean; // запись пачки идёт (П.4): кнопка «Сохранить» в спиннере
}

/** Замки по чипам: месяц открыт/закрыт для ввода (ручной, без маркировки источника). */
export function MonthChips({
  months,
  selected,
  onToggleMonth,
  locks,
  onToggleLock,
}: Pick<ToolbarProps, "months" | "selected" | "onToggleMonth" | "locks" | "onToggleLock">) {
  return (
    <div className="fp-mchips" role="group" aria-label="Месяцы: щелчок по имени — показать/скрыть колонки; замок — открыт/закрыт для ввода">
      {months.map((m, mi) => {
        const meta = monthMeta(m);
        const sel = selected.includes(mi);
        const open = locks[mi];
        return (
          <span key={m} className={`fp-mc2${sel ? " sel" : ""}${open ? " open" : ""}`}>
            <button
              type="button"
              onClick={() => onToggleMonth(mi)}
              aria-pressed={sel}
              data-tip={sel ? "Скрыть колонки месяца" : "Показать колонки месяца"}
            >
              {meta.short}
            </button>
            <button
              type="button"
              className="lk"
              onClick={() => onToggleLock(mi)}
              aria-pressed={open}
              aria-label={`${open ? "Закрыть" : "Открыть"} месяц ${meta.label}`}
              data-tip={
                open
                  ? "Месяц открыт для ввода — нажми, чтобы закрыть (замок ручной, без маркировки источника)"
                  : "Месяц закрыт для ввода — нажми, чтобы открыть (замок ручной)"
              }
            >
              {open ? "🔓" : "🔒"}
            </button>
          </span>
        );
      })}
    </div>
  );
}

/** 034/П.1 (REQ-1): пункт списков «Базис»/«Версии» — ОДНОЙ строкой:
 *  «vNN · дд.мм.гг · сл.NN» + точка статуса (⬤ согласован / ⬡ черновик) с
 *  тултипом-словом; «— новая (чистый лист)» — приглушённо. Свёрнутая метка
 *  (option.label) — компактный формат «vNN · дд.мм ⬤» (бриф П.1). */
function renderVersionOption({ option }: { option: ComboboxItem }): ReactNode {
  const o = option as unknown as VersionOption;
  if (o.isNew) {
    return <div className="fp-capopt fp-newopt">— новая (чистый лист)</div>;
  }
  const word = o.status != null ? STATUS_WORD[o.status] : undefined;
  return (
    <div className="fp-capopt">
      <span>
        v{o.load_batch_id} · {o.when}
        {o.capture_id != null ? ` · сл.${o.capture_id}` : ""}
      </span>
      {word != null && (
        <span className={`fp-dot-s ${o.status ?? ""}`} data-tip={word}>
          {" "}
          {statusDot(o.status)}
        </span>
      )}
    </div>
  );
}

export function PlanToolbar(props: ToolbarProps) {
  // Старт окна (В1): по умолчанию — прошлый месяц (окно данных = прошлый + 3 = тек + 2);
  // селекты показывают действующие значения, не пусто.
  const cur = currentMonthKey();
  const startValue = props.start ?? defaultWindowStart();
  const startOptions = [-2, -1, 0, 1].map((d) => {
    const m = addMonths(cur, d);
    return { value: m, label: `с ${monthMeta(m).short}` };
  });

  return (
    <div className="fp-toolbar">
      <SegmentedControl
        value={props.tab}
        onChange={(v) => props.onTabChange(v as "plan" | "cmp")}
        data={[
          { value: "plan", label: "Планирование" },
          { value: "cmp", label: "Сравнение итогов" },
        ]}
        aria-label="Страницы"
      />
      <div className="fp-tsep" />
      <Select
        size="xs"
        w={140}
        value={startValue}
        onChange={(v) => props.onStartChange(v ?? null)}
        data={startOptions}
        aria-label="Месяц начала окна"
        allowDeselect={false}
      />
      <Select
        size="xs"
        w={100}
        value={String(props.horizon)}
        onChange={(v) => props.onHorizonChange(Number(v ?? 4))}
        data={[
          { value: "3", label: "3 мес." },
          { value: "4", label: "4 мес." },
        ]}
        aria-label="Горизонт"
        allowDeselect={false}
      />
      {/* 034/П.1 (REQ-1): тройка «Базис / Версия / Слепок» одним рядом — единый
          формат подпись-серым/значение-основным (.fp-tfield/.fp-flabel), узкие
          ширины; пункты списков — ОДНОЙ строкой (renderOption, .fp-capopt);
          статус — точкой ⬤ согласован / ⬡ черновик (tooltip со словом). */}
      <div className="fp-tfield">
        <span className="fp-flabel">Базис</span>
        <Select
          size="xs"
          w={170}
          value={props.basisId == null ? "" : String(props.basisId)}
          onChange={(v) => props.onBasisChange(v ? Number(v) : null)}
          data={props.basisOptions}
          placeholder="нет версий"
          aria-label="Базис — эталон сравнения: версия прошлого плана (по умолчанию последний согласованный)"
          allowDeselect={false}
          disabled={props.basisOptions.length === 0}
          renderOption={renderVersionOption}
        />
      </div>
      <div className="fp-tfield">
        <span className="fp-flabel">Версия</span>
        <Select
          size="xs"
          w={175}
          value={props.versionValue}
          onChange={(v) => props.onVersionChange(v === NEW_VERSION_VALUE ? null : Number(v ?? 0) || null)}
          data={props.versionOptions}
          placeholder="новая"
          aria-label="Версия — рабочая версия под базисом (родитель записи; сюда переключает stale-диалог)"
          allowDeselect={false}
          styles={props.versionValue === NEW_VERSION_VALUE ? { input: { color: "var(--fp-null)" } } : undefined}
          renderOption={renderVersionOption}
        />
        {/* 034/П.4 (REQ-4): маркер несохранённых правок — точка у поля «Версия»
            (переезд индикатора 032/П.3): клик выставляет пару формирования. */}
        {props.unsavedFormation && (
          <button
            type="button"
            className="fp-unsaved-dot"
            data-tip={`Есть несохранённое формирование (базис v${props.unsavedFormation.basis_batch_id}, слепок ${props.unsavedFormation.capture_id}). Щелчок — выставить эту пару (базис + слепок)`}
            aria-label={`Несохранённое формирование: базис v${props.unsavedFormation.basis_batch_id}, слепок ${props.unsavedFormation.capture_id}. Перейти`}
            onClick={() => props.onJumpToFormation(props.unsavedFormation!)}
          >
            <span className="dot" />
          </button>
        )}
      </div>
      <div className="fp-tfield">
        <span className="fp-flabel">Слепок</span>
        {/* 034/П.5: без счётчика строк, дата+время; «есть план» (plan_count > 0) —
            точкой ● (подсветка 028 сохранена). */}
        <Select
          size="xs"
          w={165}
          value={props.captureId == null ? "" : String(props.captureId)}
          onChange={(v) => v && props.onCaptureChange(Number(v))}
          data={props.captures}
          placeholder="нет"
          aria-label="Слепок — срез факта формирования"
          allowDeselect={false}
          disabled={props.captures.length === 0}
          renderOption={(info) => (
            <div
              className="fp-capopt"
              style={
                (info.option as CaptureOption).plan_count > 0
                  ? { background: "var(--fp-m-blue-bg)" }
                  : undefined
              }
            >
              {info.option.label}
              {(info.option as CaptureOption).plan_count > 0 && (
                <span className="fp-dot-p" data-tip="по этому слепку уже есть план">
                  {" "}
                  ●
                </span>
              )}
            </div>
          )}
        />
      </div>
      {/* 028/П.5: индикатор режима записи — «Корректировка» (запись создаст новую
          версию того же плана) либо «Новый план»; слепок — текущий срез витрины. */}
      <div
        className={`fp-mode${props.modeIsCorrection ? " corr" : ""}`}
        data-tip={
          props.modeIsCorrection
            ? "Выбранный слепок = основе выбранной версии: «Сохранить» запишет НОВУЮ ВЕРСИЮ того же плана (plan_identity)"
            : "Слепок не совпадает с основой выбранной версии: «Сохранить» создаст новый план (identity сгенерирует сервер)"
        }
      >
        {props.modeText}
      </div>
      {captureIsStale(props.captures, props.captureId) && (
        <span
          className="fp-capnew"
          data-tip="Показан не последний слепок — есть более свежий (мягкий индикатор, не блокер)"
        >
          есть свежее
        </span>
      )}
      <div className="fp-tsep" />
      <MonthChips
        months={props.months}
        selected={props.selected}
        onToggleMonth={props.onToggleMonth}
        locks={props.locks}
        onToggleLock={props.onToggleLock}
      />
      <div className="fp-tspace" />
      <div className="fp-actions">
        {props.tab === "plan" && (
          <Button
            size="xs"
            variant="default"
            onClick={props.onDownloadBasisTemplate}
            disabled={!props.canEdit}
            title="Оперативный шаблон с меткой «Батч-основа: N» текущего слепка: заполните и загрузите в «Загрузке плана» — файл станет базисом, после этого правки можно сохранять"
          >
            Шаблон с базисом
          </Button>
        )}
        <Button
          size="xs"
          variant="default"
          leftSection={<IconDownload size={14} />}
          onClick={props.onExport}
          disabled={!props.canEdit}
          title="Выгрузка текущего экрана: «что видно — то выгружается» — месяцы, замки, фильтры строк; xlsx собирается в браузере (exceljs), серверного запроса нет"
        >
          ⤓ Excel
        </Button>
        {props.canApprove && (
          <Button
            size="xs"
            variant="default"
            onClick={props.onApprove}
            loading={props.approving ?? false}
            title="Согласовать выбранный черновик (после еженедельного совещания): статус плана → согласован, строки не меняются; повтор идемпотентен"
          >
            Согласовать
          </Button>
        )}
        <Button size="xs" variant="default" onClick={props.onResetDrafts} disabled={props.draftCount === 0}>
          Сбросить черновики
        </Button>
        <Button
          size="xs"
          onClick={props.onSave}
          disabled={!props.canEdit || props.draftCount === 0}
          loading={props.saving ?? false}
        >
          Сохранить <span className="fp-badge-n">{props.draftCount}</span>
        </Button>
      </div>
    </div>
  );
}

export { captureSelectOptions, versionSelectOptions } from "./toolbarOptions";
