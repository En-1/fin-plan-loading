// Sticky-тулбар витрины (спека §3.2, итерация 3): ОДНА строка — сегмент страниц
// «Планирование | Сравнение итогов», селекты среза (старт/горизонт/базис), чипы
// месяцев (мультивыбор показа колонок + ручной замок 🔓/🔒), кнопки ⤓ Excel /
// «Сбросить черновики» / «Сохранить (N)». Перенос при <1280 — flex-wrap; строка
// пояснений и отдельная легенда ОТСУТСТВУЮТ (происхождение — ⓘ и «?» блоков).

import { Button, SegmentedControl, Select } from "@mantine/core";
import { IconDownload } from "@tabler/icons-react";

import { addMonths, currentMonthKey, defaultWindowStart, monthMeta } from "./months";
import { captureIsStale, type CaptureOption } from "./toolbarOptions";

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
  basisVersions: { value: string; label: string }[];
  onBasisChange: (id: number | null) => void;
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
      <Select
        size="xs"
        w={210}
        value={props.basisId == null ? "" : String(props.basisId)}
        onChange={(v) => props.onBasisChange(v ? Number(v) : null)}
        data={props.basisVersions}
        placeholder="базис: нет версий"
        aria-label="Базис — план по прошлому ФП"
        allowDeselect={false}
        disabled={props.basisVersions.length === 0}
      />
      {/* 028/П.5: индикатор режима записи — «Корректировка» (запись создаст новую
          версию того же плана) либо «Новый план»; слепок — текущий срез витрины. */}
      <div
        className={`fp-mode${props.modeIsCorrection ? " corr" : ""}`}
        data-tip={
          props.modeIsCorrection
            ? "Выбранный слепок = основе выбранного базиса: «Сохранить» запишет НОВУЮ ВЕРСИЮ того же плана (plan_identity)"
            : "Слепок не совпадает с основой выбранного плана: «Сохранить» создаст новый план (identity сгенерирует сервер)"
        }
      >
        {props.modeText}
      </div>
      {/* 028/П.3: селект слепка — последние 5 grain=summary; подсветка слепков
          с планами (plan_count); не-последний слепок — мягкий индикатор. */}
      <Select
        size="xs"
        w={150}
        value={props.captureId == null ? "" : String(props.captureId)}
        onChange={(v) => v && props.onCaptureChange(Number(v))}
        data={props.captures}
        placeholder="слепок: нет"
        aria-label="Слепок-основа витрины"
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
              <span className="fp-cappn">
                {" "}
                · план {(info.option as CaptureOption).plan_count}
              </span>
            )}
          </div>
        )}
      />
      {captureIsStale(props.captures, props.captureId) && (
        <span
          className="fp-capnew"
          data-tip="Показан не последний слепок — есть более свежий (мягкий индикатор, не блокер)"
        >
          есть свежее
        </span>
      )}
      {/* 032/П.3: несохранённое формирование — кнопка-переход: правки записаны,
          но не вошли ни в один план; клик переключает селекты базиса/слепка на
          пару (витрина перечитается, scoped-выдача покажет входы пары). */}
      {props.unsavedFormation && (
        <button
          type="button"
          className="fp-unsaved"
          data-tip="Есть несохранённое формирование: правки записаны, но не вошли ни в один план. Щелчок — переключить базис и слепок на это формирование (одним кликом)"
          onClick={() => props.onJumpToFormation(props.unsavedFormation!)}
        >
          несохранённое: v{props.unsavedFormation.basis_batch_id} · сл.
          {props.unsavedFormation.capture_id}
        </button>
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

export { captureSelectOptions, basisSelectOptions } from "./toolbarOptions";
