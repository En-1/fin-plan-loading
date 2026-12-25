// Sticky-тулбар витрины (спека §3.2): ОДНА строка — сегмент страниц
// «Планирование | Сравнение итогов», тройка полей «Базис / Версия / Слепок»,
// окно (стрелки + горизонт), чипы месяцев (мультивыбор показа колонок + ручной
// замок 🔓/🔒), кнопки «Шаблон» / ⤓ Excel и три кнопки-иконки «Согласовать» /
// «Отмена» / «Сохранить». Перенос при <1280 — flex-wrap; строка пояснений и
// отдельная легенда ОТСУТСТВУЮТ (происхождение — тултипы).
//
// 038/П.6 (REQ-6, по прототипу 038): точки статуса — ВНУТРИ полей «Базис» /
// «Версия» (и «есть план» — внутри «Слепка»); текст режима записи («Корректировка
// №X» / «Новый план») — тултипом поля «Версия», режим виден голубым фоном поля
// (класс corr); «Согласовать» / «Отмена» / «Сохранить» — квадратные кнопки-иконки
// 28×28 (название — тултип + aria-label, у «Сохранить» число черновиков — бейдж в
// углу). Тексты тултипов — ТОЛЬКО из ./toolbarTips (чистый модуль + тест длин).

import { Button, SegmentedControl, Select, type ComboboxItem } from "@mantine/core";
import { IconCheck, IconDeviceFloppy, IconDownload, IconFileText, IconX } from "@tabler/icons-react";
import type { CSSProperties, ReactNode } from "react";

import { addMonths, defaultWindowStart, monthMeta } from "./months";
import { captureIsStale, type CaptureOption, NEW_VERSION_VALUE, STATUS_WORD, statusDot, type VersionOption } from "./toolbarOptions";
import {
  APPROVE_TIP,
  basisFieldTip,
  CAPTURE_PLAN_DOT_TIP,
  captureFieldTip,
  EXCEL_TIP,
  FRESH_CAPTURE_TIP,
  FRESH_VERSION_TIP,
  monthChipTip,
  monthLockTip,
  RESET_TIP,
  saveTip,
  statusDotTip,
  TEMPLATE_TIP,
  UNSAVED_FORMATION_TIP,
  versionFieldTip,
  WINDOW_EARLIER_TIP,
  WINDOW_LATER_TIP,
} from "./toolbarTips";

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
              data-tip={monthChipTip(sel)}
            >
              {meta.short}
            </button>
            <button
              type="button"
              className="lk"
              onClick={() => onToggleLock(mi)}
              aria-pressed={open}
              aria-label={`${open ? "Закрыть" : "Открыть"} месяц ${meta.label}`}
              data-tip={monthLockTip(open)}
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
      {o.status != null && (
        <span className={`fp-dot-s ${o.status}`} data-tip={statusDotTip(o.status)}>
          {" "}
          {statusDot(o.status)}
        </span>
      )}
    </div>
  );
}

/** 038/П.6: точка ВНУТРИ поля (обёртка .fp-tfwrap поверх Select, absolute у
 *  левого края): ⬤ согласован / ⬡ черновик / ● «есть план». Клик сквозь неё
 *  (pointer-events: none в screen.css — поле открывается по всей площади),
 *  поэтому тултип точки — по фокусу с клавиатуры (tabIndex); наведение мыши
 *  показывает тултип ПОЛЯ, в котором есть слово статуса. Форма точки
 *  различает статус без опоры на цвет (a11y). */
function FieldDot({
  status,
  label,
  tip,
}: {
  status: "agreed" | "draft" | "plan";
  label: string;
  tip: string;
}) {
  return (
    <span
      className={`fp-tfdot ${status}`}
      role="img"
      aria-label={label}
      data-tip={tip}
      tabIndex={0}
    />
  );
}

/** 038/П.6 (И.11): «Согласовать» / «Отмена» / «Сохранить» — квадратные
 *  кнопки-иконки 28×28 (size xs без подписи; глиф — .fp-ico-glyph, бейдж числа
 *  — .fp-badge-n в правом верхнем углу, за рамкой → root overflow visible).
 *  В loading Mantine прячет inner целиком (opacity 0 + сдвиг) — здесь inner
 *  остаётся на месте (бейдж виден всегда), гаснет только глиф (CSS). Тон рамки
 *  и глифа — токен (зелёный / красный), «Сохранить» — primary без тона. */
const ICO_STYLES = {
  root: { width: 28, minWidth: 28, height: 28, padding: 0, overflow: "visible" },
  inner: { opacity: 1, transform: "none" },
  label: { overflow: "visible", opacity: 1 },
} as const;

function icoStyles(tone?: string): Record<string, CSSProperties> {
  return {
    ...ICO_STYLES,
    root: { ...ICO_STYLES.root, ...(tone ? { color: tone, borderColor: tone } : {}) },
  };
}

export function PlanToolbar(props: ToolbarProps) {
  // Старт окна (В1): по умолчанию — прошлый месяц (окно данных = прошлый + 3 = тек + 2);
  // 035/П.6: стрелки сдвигают СТАРТ окна, действующее значение не пусто.
  const startValue = props.start ?? defaultWindowStart();
  const basisOpt = props.basisOptions.find((o) => o.value === String(props.basisId ?? ""));
  const versionOpt = props.versionOptions.find((o) => o.value === props.versionValue);
  const captureOpt = props.captures.find((o) => o.value === String(props.captureId ?? ""));
  const isNewVersion = props.versionValue === NEW_VERSION_VALUE;
  const captureHasPlan = captureOpt != null && captureOpt.plan_count > 0;
  // 038/П.6: тултип и aria-label «Сохранить» повторяют число бейджа.
  const saveLabel = saveTip(props.draftCount);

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
      {/* 034/П.1 (REQ-1) → 035/П.6 → 033/П.7 → 038/П.6: тройка «Базис / Версия /
          Слепок» компактными значениями «v26» / «v27» / «15.12 06:03» (ширины
          ~90/90/110) — подпись-серым/значение-основным (.fp-tfield/.fp-flabel),
          подпись СЛЕВА от поля (И.10: одноэтажное поле 28px); дата/статус — в
          тултипах полей (toolbarTips) и полных строках пунктов (renderOption,
          .fp-capopt). 033/REQ-7а: дропдауны — ПО СОДЕРЖИМОМУ (comboboxProps
          width max-content). 033/REQ-7б → 038/П.6: точка статуса — ВНУТРИ поля
          (⬤ зелёная согласован / ⬡ серая черновик, .fp-tfdot в обёртке
          .fp-tfwrap; input — класс .fp-tfinput: высота 28px, отступ слева под
          точку — .hasdot), файловые — «файл» без точки. */}
      <div className="fp-tfield" data-tip={basisFieldTip(basisOpt)}>
        <span className="fp-flabel">Базис</span>
        <span className={`fp-tfwrap${basisOpt?.status != null ? " hasdot" : ""}`}>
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
            classNames={{ input: "fp-tfinput" }}
            renderOption={renderVersionOption}
          />
          {basisOpt?.status != null && (
            <FieldDot
              status={basisOpt.status === "agreed" ? "agreed" : "draft"}
              label={`Статус: ${STATUS_WORD[basisOpt.status] ?? basisOpt.status}`}
              tip={statusDotTip(basisOpt.status)}
            />
          )}
        </span>
      </div>
      {/* 038/П.6 (REQ-6): режим записи («Корректировка №X» / «Новый план») —
          тултипом этого поля (2 строки + данные версии), отдельного элемента
          в тулбаре нет; режим корректировки виден голубым фоном поля (класс corr
          на обёртке → .fp-tfinput). 028/П.5: режим = производная (базис,
          версия), слепок его НЕ меняет (решения 16.12). */}
      <div
        className="fp-tfield"
        data-tip={versionFieldTip({
          modeText: props.modeText,
          modeIsCorrection: props.modeIsCorrection,
          isNew: isNewVersion,
          version: versionOpt,
        })}
      >
        <span className="fp-flabel">Версия</span>
        <span
          className={`fp-tfwrap${props.modeIsCorrection ? " corr" : ""}${versionOpt?.status != null ? " hasdot" : ""}`}
        >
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
            classNames={{ input: "fp-tfinput" }}
            styles={isNewVersion ? { input: { color: "var(--fp-null)" } } : undefined}
            renderOption={renderVersionOption}
          />
          {versionOpt?.status != null && (
            <FieldDot
              status={versionOpt.status === "agreed" ? "agreed" : "draft"}
              label={`Статус: ${STATUS_WORD[versionOpt.status] ?? versionOpt.status}`}
              tip={statusDotTip(versionOpt.status)}
            />
          )}
        </span>
        {/* 034/П.4 (REQ-4): маркер несохранённых правок — точка у поля «Версия»
            (переезд индикатора 032/П.3): клик выставляет пару формирования. */}
        {props.unsavedFormation && (
          <button
            type="button"
            className="fp-unsaved-dot"
            data-tip={UNSAVED_FORMATION_TIP}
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
          <button type="button" className="fp-fresh-dot" data-tip={FRESH_VERSION_TIP} aria-label={FRESH_VERSION_TIP}>
            <span className="dot" />
          </button>
        )}
      </div>
      <div className="fp-tfield" data-tip={captureFieldTip(captureOpt, props.captures)}>
        <span className="fp-flabel">Слепок</span>
        {/* 034/П.5 → 035/П.6 → 038/П.6: свёрнутая метка «15.12 06:03» (дата+время,
            сл.NN — в тултипе и полной строке пункта); «есть план» (plan_count
            > 0) — точкой ● ВНУТРИ поля (подсветка 028 сохранена). */}
        <span className={`fp-tfwrap${captureHasPlan ? " hasdot" : ""}`}>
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
            classNames={{ input: "fp-tfinput" }}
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
                  <span className="fp-dot-p" data-tip={CAPTURE_PLAN_DOT_TIP}>
                    {" "}
                    ●
                  </span>
                )}
              </div>
            )}
          />
          {captureHasPlan && (
            <FieldDot status="plan" label={CAPTURE_PLAN_DOT_TIP} tip={CAPTURE_PLAN_DOT_TIP} />
          )}
        </span>
        {/* 035/П.6 → 036/П.2 (REQ-4д): «есть свежее» — ТОЧКА у поля «Слепок»,
            тултип короткий «Есть свежий слепок»; мягкий индикатор, не блокер
            (028/П.3). */}
        {captureIsStale(props.captures, props.captureId) && (
          <button type="button" className="fp-fresh-dot" data-tip={FRESH_CAPTURE_TIP} aria-label={FRESH_CAPTURE_TIP}>
            <span className="dot" />
          </button>
        )}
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
          data-tip={WINDOW_EARLIER_TIP}
        >
          ‹
        </button>
        <button
          type="button"
          className="fp-wbtn"
          onClick={() => props.onStartChange(addMonths(startValue, 1))}
          aria-label="Окно на месяц позже"
          data-tip={WINDOW_LATER_TIP}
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
      {/* 038/П.6 (И.11, Р.5): «Шаблон» и ⤓ Excel — БЕЗ ИЗМЕНЕНИЙ (глиф / глиф +
          подпись, размер xs; решение владельца 25.12) — меняется только текст
          тултипа (единый механизм data-tip у всех кнопок тулбара). Дальше — три
          квадратные кнопки-иконки 28×28: название — тултип + aria-label. */}
      <div className="fp-actions">
        {props.tab === "plan" && (
          <Button
            size="xs"
            variant="default"
            onClick={props.onDownloadBasisTemplate}
            disabled={!props.canEdit}
            data-tip={TEMPLATE_TIP}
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
          data-tip={EXCEL_TIP}
        >
          ⤓ Excel
        </Button>
        {/* 036/П.2 (REQ-4в): «Согласовать» — ЗЕЛЁНАЯ рамка и глиф (токен --fp-ok
            #257a35 на #fff — 4,9:1 ≥ 4,5:1). Логика disabled/loading прежняя. */}
        {props.canApprove && (
          <Button
            size="xs"
            variant="outline"
            onClick={props.onApprove}
            loading={props.approving ?? false}
            data-tip={APPROVE_TIP}
            aria-label="Согласовать"
            styles={icoStyles("var(--fp-ok)")}
          >
            <span className="fp-ico-glyph">
              <IconCheck size={15} />
            </span>
          </Button>
        )}
        {/* 036/П.2 (REQ-4г, решение В2): «Отмена» — КРАСНАЯ рамка и глиф (токен
            --fp-danger #c92a2a на #fff — 5,9:1); disabled при 0 черновиков. */}
        <Button
          size="xs"
          variant="outline"
          onClick={props.onResetDrafts}
          disabled={props.draftCount === 0}
          data-tip={RESET_TIP}
          aria-label="Отмена"
          styles={icoStyles("var(--fp-danger)")}
        >
          <span className="fp-ico-glyph">
            <IconX size={15} />
          </span>
        </Button>
        {/* «Сохранить» — единственная ЗАЛИТАЯ кнопка (primary): диалог
            подтверждения открывается сразу (снимок сверки + «Записать»). Число
            несохранённых черновиков — бейджем в правом верхнем углу (виден
            всегда, включая 0); тултип и aria-label повторяют число. */}
        <Button
          size="xs"
          onClick={props.onSave}
          disabled={!props.canEdit || props.draftCount === 0}
          loading={props.saving ?? false}
          data-tip={saveLabel}
          aria-label={saveLabel}
          styles={ICO_STYLES}
        >
          <span className="fp-ico-glyph">
            <IconDeviceFloppy size={15} />
          </span>
          <span className="fp-badge-n fp-badge-corner">{props.draftCount}</span>
        </Button>
      </div>
    </div>
  );
}

export { captureSelectOptions, versionSelectOptions } from "./toolbarOptions";
