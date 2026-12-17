// Клетки ввода витрины (спека §7 InlineCell/CellMenu): клик → инпут в клетке
// (Enter — черновик, Esc — отмена, blur — записать; невалидное — красная рамка,
// не выходит), ⋯/двойной клик — форма (корректировка) / редактор (перенос),
// маркер ● черновика — JS-тултип со старым значением и [Откатить]. Серебро и
// закрытые месяцы — locked (Q10: замки закрывают корректировки, не переносы).

import { useEffect, useRef, useState } from "react";

import { fmt, fmtC, signedG } from "./formulas";
import { numToInput, parseNum, type DraftCorrection, type DraftTransfer } from "./drafts";
import { cellCls } from "./Cells";
import { JsTip } from "./JsTip";

/** Клетка корректировки: направление × группа × индекс месяца. */
export interface CorrEditKey {
  direction: string;
  group: string;
  mi: number;
}

/** Клетка переноса: группа × индекс месяца X (правка X → X+1). */
export interface TrfEditKey {
  group: string;
  mi: number;
}

/** Клетка в инлайн-редактировании: таблица заказов (корректировка) или
 *  выпуска (перенос) — ровно одна в каждый момент. */
export type EditingCell = ({ kind: "corr" } & CorrEditKey) | ({ kind: "trf" } & TrfEditKey);

// ─── Инлайн-инпут в клетке ───────────────────────────────────────────────────

/**
 * Инпут числа в клетке: Enter — черновик, Esc — отмена, blur — записать;
 * пусто — отмена; не-число и нарушение check — красная рамка, фокус не
 * отпускается (спека §7: «невалидное — не выходит»). Двойной клик — форма.
 */
export function InlineNumInput({
  initial,
  placeholder,
  ariaLabel,
  tip,
  check,
  onCommit,
  onCancel,
  onOpenForm,
}: {
  initial: number | null;
  placeholder: string;
  ariaLabel: string;
  tip?: string;
  /** Проверка числа (итог переноса > 0): текст ошибки либо null. */
  check?: (v: number) => string | null;
  onCommit: (v: number) => void;
  onCancel: () => void;
  /** Двойной клик по инпуту — форма/редактор, без предварительного Esc (§8). */
  onOpenForm: () => void;
}) {
  const [raw, setRaw] = useState(initial == null ? "" : numToInput(initial));
  const [err, setErr] = useState<string | null>(null);
  const ref = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (el) {
      el.focus();
      el.select();
    }
  }, []);

  const tryCommit = (): boolean => {
    const t = raw.trim();
    if (t === "") {
      onCancel(); // пусто = отмена
      return true;
    }
    const v = parseNum(t);
    if (v == null) {
      setErr("Не число — правка не записана (Esc — отмена)");
      return false;
    }
    const problem = check?.(v) ?? null;
    if (problem != null) {
      setErr(problem);
      return false;
    }
    onCommit(v);
    return true;
  };

  return (
    <div className={cellCls("fp-inpcell", err && "err")} data-tip={tip}>
      <input
        ref={ref}
        className="fp-inp"
        type="text"
        inputMode="decimal"
        aria-label={ariaLabel}
        aria-invalid={err != null}
        placeholder={placeholder}
        value={raw}
        onChange={(e) => {
          setRaw(e.target.value);
          if (err) setErr(null);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            tryCommit();
          } else if (e.key === "Escape") {
            e.preventDefault();
            onCancel();
          }
        }}
        onBlur={() => {
          if (!tryCommit()) ref.current?.focus(); // невалидное не выходит
        }}
        onDoubleClick={(e) => {
          e.preventDefault();
          onOpenForm();
        }}
      />
      {err && (
        <div className="fp-inperr" role="alert">
          {err}
        </div>
      )}
    </div>
  );
}

// ─── Клетка «Коррект ручная» (таблица заказов) ──────────────────────────────

export function CorrCell({
  sep,
  editing,
  value,
  oldValue,
  draft,
  ariaLabel,
  onEdit,
  onCommit,
  onCancel,
  onOpenForm,
  onRevert,
}: {
  sep: boolean;
  editing: boolean;
  /** Действующее значение: черновик перекрывает сохранённое; null — не задано. */
  value: number | null;
  /** Сохранённое значение снимка — «старое» в тултипе черновика. */
  oldValue: number | null;
  draft: DraftCorrection | null;
  ariaLabel: string;
  onEdit: () => void;
  onCommit: (v: number) => void;
  onCancel: () => void;
  onOpenForm: () => void;
  /** [Откатить] тултипа: черновик удаляется, клетка — к базису. */
  onRevert: () => void;
}) {
  if (editing) {
    return (
      <div className={cellCls("fp-td", "editing", sep && "gsep")}>
        <InlineNumInput
          initial={value}
          placeholder="−12 000,00"
          ariaLabel={ariaLabel}
          tip="Enter — записать черновик · Esc — отмена · двойной клик — форма с основанием"
          onCommit={onCommit}
          onCancel={onCancel}
          onOpenForm={onOpenForm}
        />
      </div>
    );
  }
  const tip = "Клик — быстрый ввод (Enter записывает черновик) · двойной клик или ⋯ — форма с основанием";
  return (
    <div className={cellCls("fp-td", sep && "gsep")}>
      <div className="fp-cellwrap">
        <button
          type="button"
          className={cellCls("fp-cellbtn", value != null && "set", draft && "draft")}
          onClick={onEdit}
          onDoubleClick={onOpenForm}
          aria-label={ariaLabel}
          data-tip={tip}
        >
          {value == null ? <span style={{ opacity: 0.6 }}>ввести…</span> : fmtC(value)}
        </button>
        {draft && (
          <JsTip
            content={
              <>
                <div className="fp-jt-h">Черновик · не сохранён</div>
                <div className="fp-jt-o">
                  {oldValue == null ? "не задано" : fmtC(oldValue)} → <b>{fmtC(draft.value)}</b>
                  <br />
                  основание:{" "}
                  {draft.basis && draft.basis.trim().length > 0
                    ? draft.basis
                    : "не задано — понадобится при «Сохранить»"}
                </div>
                <div className="fp-jt-b">
                  <button type="button" onClick={onRevert}>
                    Откатить
                  </button>
                </div>
              </>
            }
          >
            {(p) => (
              <button type="button" className="fp-dmk" aria-label="Черновик — откатить" {...p} />
            )}
          </JsTip>
        )}
        <button
          type="button"
          className="dots"
          onClick={onOpenForm}
          aria-label="Форма: значение, основание, история"
          data-tip="Форма: значение, основание, история правок"
        >
          ⋯
        </button>
      </div>
    </div>
  );
}

// ─── Клетка «Перенос» (таблица выпуска) ─────────────────────────────────────

/** Строка черновика переноса в тултипе маркера: пара, клетки со знаком (033/П.6:
 *  from-месяц −M, to-месяц +M — минус-масса переворачивает клетки). */
function transferDraftLine(t: DraftTransfer): string {
  return `${t.from.slice(2)} → ${t.to.slice(2)}: ${signedG(-t.mass)} / ${signedG(t.mass)}`;
}

export function TrfCell({
  sep,
  editing,
  tr,
  outDraft,
  draftsTouching,
  savedActive,
  ariaLabel,
  tip,
  onEdit,
  onCommit,
  onCancel,
  onOpenEditor,
  onRevert,
}: {
  sep: boolean;
  editing: boolean;
  /** C(X) = ПереносВ − ПереносИз (действующие входы + черновики). */
  tr: number;
  /** Исходящий черновик из X — предзаполнение инпута итогом. */
  outDraft: DraftTransfer | null;
  /** Черновики, касающиеся клетки (исходящий/приходящий) — маркер ●. */
  draftsTouching: DraftTransfer[];
  savedActive: boolean;
  ariaLabel: string;
  tip: string;
  onEdit: () => void;
  onCommit: (v: number) => void;
  onCancel: () => void;
  onOpenEditor: () => void;
  /** [Откатить] тултипа: исходящий черновик убирается (приходящий живёт). */
  onRevert: () => void;
}) {
  if (editing) {
    return (
      <div className={cellCls("fp-td", "editing", sep && "gsep")}>
        <InlineNumInput
          initial={outDraft?.mass ?? null}
          placeholder="85 000"
          ariaLabel={ariaLabel}
          tip="Итог переноса X → X+1 (минус = обратный перенос X+1 → X): в X минус, в следующем плюс · Enter — черновик · Esc — отмена · двойной клик — редактор «База ± Плановый запуск»"
          check={(v) =>
            v === 0 ? "Итог переноса не может быть 0 (минус — обратный перенос; состав «база ± запуск» — ⋯ или двойной клик)" : null
          }
          onCommit={onCommit}
          onCancel={onCancel}
          onOpenForm={onOpenEditor}
        />
      </div>
    );
  }
  const empty = tr === 0 && !outDraft && !draftsTouching.length && !savedActive;
  return (
    <div className={cellCls("fp-td", sep && "gsep")}>
      <div className="fp-cellwrap">
        <button
          type="button"
          className={cellCls("fp-cellbtn", !empty && "set", outDraft && "draft")}
          onClick={onEdit}
          onDoubleClick={onOpenEditor}
          aria-label={ariaLabel}
          data-tip={tip}
        >
          {fmt(tr)}
        </button>
        {draftsTouching.length > 0 && (
          <JsTip
            content={
              <>
                <div className="fp-jt-h">Черновик переноса · не сохранён</div>
                {draftsTouching.map((t) => (
                  <div className="fp-jt-o" key={t.id}>
                    {transferDraftLine(t)}
                    {t.comp ? (
                      <>
                        <br />
                        состав: {t.comp}
                      </>
                    ) : null}
                    <br />
                    основание:{" "}
                    {t.basis && t.basis.trim().length > 0
                      ? t.basis
                      : "не задано — понадобится при «Сохранить»"}
                  </div>
                ))}
                {outDraft && (
                  <div className="fp-jt-b">
                    <button type="button" onClick={onRevert}>
                      Убрать черновик
                    </button>
                  </div>
                )}
              </>
            }
          >
            {(p) => (
              <button type="button" className="fp-dmk" aria-label="Черновик переноса — откатить" {...p} />
            )}
          </JsTip>
        )}
        <button
          type="button"
          className="dots"
          onClick={onOpenEditor}
          aria-label="Редактор переноса «База ± Плановый запуск»"
          data-tip="Редактор «База ⟲ ± Плановый запуск = итог» (двойной клик по клетке — то же; список и откаты — внутри)"
        >
          ⋯
        </button>
      </div>
    </div>
  );
}
