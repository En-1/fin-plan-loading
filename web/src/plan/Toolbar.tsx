// Sticky-тулбар витрины (спека §3.2, итерация 3): ОДНА строка — сегмент страниц
// «Планирование | Сравнение итогов», селекты среза (старт/горизонт/базис), чипы
// месяцев (мультивыбор показа колонок + ручной замок 🔓/🔒), кнопки ⤓ Excel /
// «Сбросить черновики» / «Сохранить (N)». Перенос при <1280 — flex-wrap; строка
// пояснений и отдельная легенда ОТСУТСТВУЮТ (происхождение — ⓘ и «?» блоков).

import { Button, SegmentedControl, Select, type ComboboxItem } from "@mantine/core";
import { IconDeviceFloppy, IconFileText, IconDownload } from "@tabler/icons-react";
import type { ReactNode } from "react";

import { addMonths, defaultWindowStart, monthMeta } from "./months";
import { captureIsStale, type CaptureOption, NEW_VERSION_VALUE, STATUS_WORD, statusDot, type VersionOption } from "./toolbarOptions";

export interface ToolbarProps {
  tab: "plan" | "cmp";
  onTabChange: (tab: "plan" | "cmp") => void;
  /** 035/П.6: окно — стрелки ‹ › (сдвиг старта на месяц) + микро-селект «3/4»
   *  слева от чипов месяцев: селекты окна свёрнуты, функциональность прежняя
   *  (контрол общий для обеих вкладок). */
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
  /** 036/П.2 (REQ-3): мягкая точка «есть свежая версия» — в versions_under
   *  есть версии свежее выбранной; индикатор, не блокер. */
  versionFresh: boolean;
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
                  ? "Месяц открыт для ввода — нажми, чтобы закрыть"
                  : "Месяц закрыт для ввода — нажми, чтобы открыть"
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
 *  (option.label) — «vNN»/«vNN файл» (033/REQ-7б: точка статуса — у поля). */
function renderVersionOption({ option }: { option: ComboboxItem }): ReactNode {
  const o = option as unknown as VersionOption;
  if (o.isNew) {
    return <div className="fp-capopt fp-newopt">— новая (чистый лист)</div>;
  }
  const word = o.status != null ? STATUS_WORD[o.status] : undefined;
  return (
    <div className="fp-capopt">
      <span>
        v{o.load_batch_id}
        {o.when ? ` · ${o.when}` : ""}
        {o.capture_id != null ? ` · сл.${o.capture_id}` : ""}
        {word == null ? " · файл" : ""}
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
  // 035/П.6: стрелки сдвигают СТАРТ окна, действующее значение не пусто.
  const startValue = props.start ?? defaultWindowStart();
  /** Тултипы полей тройки (035/П.6: дата/статус — в тултипах, метки компактны). */
  const tipOf = (o: { load_batch_id: number; when: string; capture_id: number | null; status: string | null } | undefined) =>
    o == null
      ? undefined
      : `v${o.load_batch_id}${o.when ? ` · ${o.when}` : ""}${o.capture_id != null ? ` · сл.${o.capture_id}` : ""}${
          o.status != null ? ` · ${STATUS_WORD[o.status] ?? o.status}` : " · файл"
        }`;
  const basisOpt = props.basisOptions.find((o) => o.value === String(props.basisId ?? ""));
  const versionOpt = props.versionOptions.find((o) => o.value === props.versionValue);
  const captureOpt = props.captures.find((o) => o.value === String(props.captureId ?? ""));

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
      {/* 034/П.1 (REQ-1) → 035/П.6 → 033/П.7: тройка «Базис / Версия / Слепок»
          компактными значениями «v26» / «v27» / «15.12 06:03» (ширины
          ~90/90/110) — подпись-серым/значение-основным (.fp-tfield/.fp-flabel);
          дата/статус — в тултипах полей и полных строках пунктов (renderOption,
          .fp-capopt). 033/REQ-7а: дропдауны — ПО СОДЕРЖИМОМУ (comboboxProps
          width max-content): опция помещается целиком, дропдаун шире поля.
          033/REQ-7б: точка статуса — У ПОЛЯ (⬤ зелёная согласован / ⬡ серая
          черновик, .fp-dot-s), файловые — «файл» без точки. */}
      <div className="fp-tfield" data-tip={tipOf(basisOpt)}>
        <span className="fp-flabel">Базис</span>
        <Select
          size="xs"
          w={90}
          comboboxProps={{ width: "max-content" }}
          value={props.basisId == null ? "" : String(props.basisId)}
          onChange={(v) => props.onBasisChange(v ? Number(v) : null)}
          data={props.basisOptions}
          placeholder="—"
          aria-label="Базис — эталон: согласованная версия или файловый план (дефолт — последний согласованный)"
          allowDeselect={false}
          disabled={props.basisOptions.length === 0}
          renderOption={renderVersionOption}
        />
        {basisOpt?.status != null && (
          <span
            className={`fp-dot-s ${basisOpt.status}`}
            data-tip={STATUS_WORD[basisOpt.status] ?? basisOpt.status}
          >
            {statusDot(basisOpt.status)}
          </span>
        )}
      </div>
      <div className="fp-tfield" data-tip={tipOf(versionOpt)}>
        <span className="fp-flabel">Версия</span>
        <Select
          size="xs"
          w={90}
          comboboxProps={{ width: "max-content" }}
          value={props.versionValue}
          onChange={(v) => props.onVersionChange(v === NEW_VERSION_VALUE ? null : Number(v ?? 0) || null)}
          data={props.versionOptions}
          placeholder="новая"
          aria-label="Версия — рабочая версия под базисом (родитель записи; сюда переключает stale-диалог)"
          allowDeselect={false}
          styles={props.versionValue === NEW_VERSION_VALUE ? { input: { color: "var(--fp-null)" } } : undefined}
          renderOption={renderVersionOption}
        />
        {versionOpt?.status != null && (
          <span
            className={`fp-dot-s ${versionOpt.status}`}
            data-tip={STATUS_WORD[versionOpt.status] ?? versionOpt.status}
          >
            {statusDot(versionOpt.status)}
          </span>
        )}
        {/* 034/П.4 (REQ-4): маркер несохранённых правок — точка у поля «Версия»
            (переезд индикатора 032/П.3): клик выставляет пару формирования. */}
        {props.unsavedFormation && (
          <button
            type="button"
            className="fp-unsaved-dot"
            data-tip="Несохранённое формирование — клик выставляет пару базис + слепок"
            aria-label={`Несохранённое формирование: базис v${props.unsavedFormation.basis_batch_id}, слепок ${props.unsavedFormation.capture_id}. Перейти`}
            onClick={() => props.onJumpToFormation(props.unsavedFormation!)}
          >
            <span className="dot" />
          </button>
        )}
        {/* 036/П.2 (REQ-3): мягкая точка «есть свежая версия» — в списке под
            эталоном есть версии свежее выбранной. Индикатор, не блокер:
            выбор версии — решение пользователя, 036/П.1 («свежего поверх
            выбора» не существует); НИЧЕГО не переключает. */}
        {props.versionFresh && (
          <button
            type="button"
            className="fp-fresh-dot"
            data-tip="Есть свежая версия"
            aria-label="Есть свежая версия"
          >
            <span className="dot" />
          </button>
        )}
      </div>
      <div className="fp-tfield" data-tip={captureOpt?.full}>
        <span className="fp-flabel">Слепок</span>
        {/* 034/П.5 → 035/П.6: свёрнутая метка «15.12 06:03» (дата+время, сл.NN —
            в тултипе и полной строке пункта); «есть план» (plan_count > 0) —
            точкой ● (подсветка 028 сохранена). */}
        <Select
          size="xs"
          w={110}
          comboboxProps={{ width: "max-content" }}
          value={props.captureId == null ? "" : String(props.captureId)}
          onChange={(v) => v && props.onCaptureChange(Number(v))}
          data={props.captures}
          placeholder="нет"
          aria-label="Слепок — срез факта (последний по умолчанию)"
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
              <span>{(info.option as CaptureOption).full ?? info.option.label}</span>
              {(info.option as CaptureOption).plan_count > 0 && (
                <span className="fp-dot-p" data-tip="по этому слепку уже есть план">
                  {" "}
                  ●
                </span>
              )}
            </div>
          )}
        />
        {/* 035/П.6 → 036/П.2 (REQ-4д): «есть свежее» — ТОЧКА у поля «Слепок»,
            тултип короткий «Есть свежий слепок»; мягкий индикатор, не блокер
            (028/П.3). */}
        {captureIsStale(props.captures, props.captureId) && (
          <button
            type="button"
            className="fp-fresh-dot"
            data-tip="Есть свежий слепок"
            aria-label="Есть свежий слепок"
          >
            <span className="dot" />
          </button>
        )}
      </div>
      {/* 028/П.5 → 035/П.3: режим = производная (базис, версия): «Корректировка №X»
          (запись — новая версия цепочки: входы последней версии + текущие
          черновики) либо «Новый план»; полный текст — тултип. Слепок режим НЕ
          меняет (строгость v8 «слепок = основе версии» снята, решения 16.12). */}
      <div
        className={`fp-mode${props.modeIsCorrection ? " corr" : ""}`}
        data-tip={
          props.modeIsCorrection
            ? "Корректировка: «Сохранить» запишет новую версию того же плана"
            : "Новый план: «Сохранить» создаст новый план"
        }
      >
        {props.modeText}
      </div>
      <div className="fp-tsep" />
      {/* 035/П.6: окно — стрелки ‹ › (сдвиг старта на месяц) + микро-селект «3/4»
          (горизонт), слева от чипов месяцев; чипы остаются в тулбаре. */}
      <div className="fp-wnav" role="group" aria-label="Окно: сдвиг старта на месяц">
        <button
          type="button"
          className="fp-wbtn"
          onClick={() => props.onStartChange(addMonths(startValue, -1))}
          aria-label="Окно на месяц раньше"
          data-tip="Сдвинуть окно на месяц раньше"
        >
          ‹
        </button>
        <button
          type="button"
          className="fp-wbtn"
          onClick={() => props.onStartChange(addMonths(startValue, 1))}
          aria-label="Окно на месяц позже"
          data-tip="Сдвинуть окно на месяц позже"
        >
          ›
        </button>
      </div>
      <Select
        size="xs"
        w={52}
        value={String(props.horizon)}
        onChange={(v) => props.onHorizonChange(Number(v ?? 4))}
        data={[
          { value: "3", label: "3" },
          { value: "4", label: "4" },
        ]}
        aria-label="Горизонт окна, месяцев"
        allowDeselect={false}
      />
      <MonthChips
        months={props.months}
        selected={props.selected}
        onToggleMonth={props.onToggleMonth}
        locks={props.locks}
        onToggleLock={props.onToggleLock}
      />
      <div className="fp-tspace" />
      {/* 035/П.6: текст — только у «Сохранить N» (primary); остальные — глифы
          с тултипами (владелец: «4 кнопки — это много»), ⤓ Excel — как был. */}
      <div className="fp-actions">
        {props.tab === "plan" && (
          <Button
            size="xs"
            variant="default"
            onClick={props.onDownloadBasisTemplate}
            disabled={!props.canEdit}
            title="Шаблон с базисом: заполнить и загрузить в «Загрузке плана» — файл станет базисом"
          >
            {/* 033/REQ-7в: иконка «документ» (прежде эмодзи 📄) — простой
                контурный глиф, как у «Согласовать»/«Отменить». */}
            <IconFileText size={14} />
          </Button>
        )}
        <Button
          size="xs"
          variant="default"
          leftSection={<IconDownload size={14} />}
          onClick={props.onExport}
          disabled={!props.canEdit}
          title="Выгрузка текущего экрана — «что видно — то выгружается»"
        >
          ⤓ Excel
        </Button>
        {/* 036/П.2 (REQ-4в): «Согласовать» — ЗЕЛЁНАЯ (токен --fp-ok #257a35 на
            #fff — 4,9:1 ≥ 4,5:1 для глифа-действия с тултипом). */}
        {props.canApprove && (
          <Button
            size="xs"
            variant="outline"
            onClick={props.onApprove}
            loading={props.approving ?? false}
            title="Согласовать черновик: статус → согласованный, версия станет эталоном"
            styles={{ root: { color: "var(--fp-ok)", borderColor: "var(--fp-ok)" } }}
          >
            ✓
          </Button>
        )}
        {/* 036/П.2 (REQ-4г, решение В2): «Отменить» — значок ✕, КРАСНАЯ
            (токен --fp-danger #c92a2a на #fff — 5,9:1). */}
        <Button
          size="xs"
          variant="outline"
          onClick={props.onResetDrafts}
          disabled={props.draftCount === 0}
          title="Отменить несохранённые правки черновиков"
          styles={{ root: { color: "var(--fp-danger)", borderColor: "var(--fp-danger)" } }}
        >
          ✕
        </Button>
        {/* 035/П.5: «Сохранить» — ЕДИНСТВЕННАЯ кнопка с текстом (primary):
            диалог подтверждения открывается сразу (снимок сверки + «Записать»).
            033/REQ-7в: иконка «дискета» (IconDeviceFloppy) — простой глиф. */}
        <Button
          size="xs"
          leftSection={<IconDeviceFloppy size={14} />}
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
