// Диалоги ввода (спека §7): EditForm — корректировка объёма заказов (значение +
// основание required Р-7 + live «ЕщеЗаяв/План новый» + история из аудита),
// TransferEditor — «База ⟲ ± Плановый запуск = итог» (живой итог, Enter —
// черновик, состав — в комментарий), TransferForm — список пар и откаты
// (FR-031, основание НЕобязательно при вводе, предупреждение «X+1 вне окна»).
// Диалоги — Mantine Modal: фокус-ловушка, Esc, возврат фокуса (чек-лист I.15).

import { useEffect, useState, type ReactNode } from "react";
import {
  Alert,
  Button,
  Group,
  Modal,
  Select,
  Stack,
  Text,
  Textarea,
  TextInput,
} from "@mantine/core";

import { getDeclaredAudit, type DeclaredAuditItem } from "../api";
import { fmt, fmtC, r2 } from "./formulas";
import { addMonths, monthMeta } from "./months";
import { numToInput, parseNum } from "./drafts";

const MODAL_A11Y = {
  trapFocus: true,
  closeOnEscape: true,
  returnFocus: true,
  closeOnClickOutside: false,
} as const;

const ERR_NUM = "Введите число (например −12000,5 или 0)";
const ERR_BASIS = "Основание обязательно (мин. 3 символа)";

// ─── История правок ключа (GET /declared-inputs/audit — дровер формы) ────────

function AuditHistory({
  directionCode,
  group,
  period,
}: {
  directionCode: string | null;
  group: string;
  period: string;
}): ReactNode {
  const [items, setItems] = useState<DeclaredAuditItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setItems(null);
    setError(null);
    if (directionCode == null) {
      setItems([]);
      return () => {
        alive = false;
      };
    }
    getDeclaredAudit({
      period,
      request_period: period,
      direction_code: directionCode,
      analytic_group_code: group,
    })
      .then((r) => {
        if (alive) setItems(r.items);
      })
      .catch((e) => {
        if (alive) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      alive = false;
    };
  }, [directionCode, group, period]);

  if (error) {
    return (
      <Text size="sm" c="dimmed">
        История недоступна: {error}. Ввод продолжает работать.
      </Text>
    );
  }
  if (items == null) {
    return <Text size="sm" c="dimmed">История правок загружается…</Text>;
  }
  if (!items.length) {
    return <Text size="sm" c="dimmed">Правок по этому ключу не было.</Text>;
  }
  return (
    <Stack gap={6}>
      {items.map((it) => (
        <div key={`${it.batch_id}-${it.loaded_at}`} className="fp-audit-it">
          <Text size="sm" fw={600} span>
            {it.loaded_by}
          </Text>
          <Text size="sm" c="dimmed" span>
            {" "}
            · {it.loaded_at.replace("T", " ").slice(0, 16)}
          </Text>
          <br />
          <Text size="sm" span>
            {it.old_mass_g == null ? "не задано" : fmtC(Number(it.old_mass_g))} →{" "}
            <b>{fmtC(Number(it.new_mass_g))}</b>
          </Text>
          <br />
          <Text size="sm" c="dimmed" span>
            основание: {it.external_ref || "—"}
          </Text>
        </div>
      ))}
      <Text size="xs" c="dimmed">
        Откат — всегда новая правка (FR-031); удаление записей аудита не предусмотрено.
      </Text>
    </Stack>
  );
}

// ─── Форма корректировки (⋯ / двойной клик по клетке «Коррект ручная») ───────

export interface CorrFormMeta {
  direction: string;
  directionCode: string | null;
  group: string;
  groupName: string;
  monthKey: string;
  monthLabel: string;
  monthOpen: boolean;
}

export function CorrectionFormModal({
  opened,
  onClose,
  meta,
  current,
  preview,
  onSubmit,
}: {
  opened: boolean;
  onClose: () => void;
  meta: CorrFormMeta;
  /** Действующее значение (черновик > сохранённое) и основание черновика. */
  current: { value: number | null; basis: string };
  /** Расчёт строки до правки: ЕщеЗаяв и План новый (live-пересчёт в форме). */
  preview: { ez: number; pn: number };
  onSubmit: (value: number, basis: string) => void;
}) {
  const [raw, setRaw] = useState(current.value == null ? "" : numToInput(current.value));
  const [basis, setBasis] = useState(current.basis);
  const [errV, setErrV] = useState<string | null>(null);
  const [errB, setErrB] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [version, setVersion] = useState(0);

  // повторное открытие того же ключа — поля из действующего значения
  useEffect(() => {
    if (opened) {
      setRaw(current.value == null ? "" : numToInput(current.value));
      setBasis(current.basis);
      setErrV(null);
      setErrB(null);
      setVersion((v) => v + 1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, meta.direction, meta.group, meta.monthKey]);

  const v = parseNum(raw.trim());
  const km = current.value ?? 0;
  const newEz = v == null ? preview.ez : r2(preview.ez - km + v);
  const newPn = v == null ? preview.pn : r2(preview.pn - km + v);

  const submit = () => {
    const pv = parseNum(raw.trim());
    setErrV(pv == null ? ERR_NUM : null);
    setErrB(basis.trim().length < 3 ? ERR_BASIS : null);
    if (pv != null && basis.trim().length >= 3) onSubmit(pv, basis.trim());
  };

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title="Корректировка объёма заказов"
      {...MODAL_A11Y}
      size={430}
    >
      {/* портал Modal живёт вне .fp-screen — токены и локальные стили нужны внутри */}
      <div className="fp-screen">
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {meta.direction} × {meta.groupName} · {meta.monthLabel} ·{" "}
          <b style={{ color: meta.monthOpen ? "var(--fp-ok)" : "var(--fp-warn)" }}>
            {meta.monthOpen ? "месяц открыт" : "месяц закрыт для корректировок"}
          </b>
        </Text>
        <div>
          <Text size="sm" c="dimmed">
            Текущее значение
          </Text>
          <Text fw={700} fz="md" style={{ display: "inline" }}>
            {current.value == null ? "не задано" : `${fmtC(current.value)} г`}
          </Text>{" "}
          <Button
            variant="subtle"
            size="compact-xs"
            onClick={() => setShowHistory((s) => !s)}
            aria-expanded={showHistory}
          >
            история ⓘ
          </Button>
        </div>
        {showHistory && (
          <AuditHistory
            directionCode={meta.directionCode}
            group={meta.group}
            period={meta.monthKey}
          />
        )}
        <TextInput
          key={`v-${version}`}
          label="Новое значение, г"
          description="абсолют; может быть отрицательным"
          placeholder="например, −12 000,00"
          inputMode="decimal"
          value={raw}
          error={errV}
          onChange={(e) => {
            setRaw(e.target.value);
            if (errV) setErrV(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              submit();
            }
          }}
          data-autofocus
        />
        <Textarea
          label={
            <span>
              Основание <span style={{ color: "var(--fp-danger)" }}>*</span>
            </span>
          }
          description="согласование с менеджером — попадёт в аудит (Р-7)"
          placeholder="С кем и когда согласовано, что именно"
          value={basis}
          error={errB}
          onChange={(e) => {
            setBasis(e.target.value);
            if (errB) setErrB(null);
          }}
        />
        <div className="fp-corr-prev">
          ЕщеЗаяв: <b>{fmt(preview.ez)}</b> → <b>{fmt(newEz)}</b> · План новый:{" "}
          <b>{fmt(preview.pn)}</b> → <b>{fmt(newPn)}</b>
        </div>
        {newPn < 0 && (
          <Text size="xs" c="var(--fp-warn)">
            Правка делает План новый отрицательным — перезаказ, проверь основание.
          </Text>
        )}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            Отменить
          </Button>
          <Button onClick={submit}>Записать черновик</Button>
        </Group>
      </Stack>
      </div>
    </Modal>
  );
}

// ─── Редактор переноса «База ⟲ ± Плановый запуск = итог» (⋯ / двойной клик) ──

export interface TrfEditorMeta {
  group: string;
  groupName: string;
  from: string;
  fromShort: string;
  to: string;
  toShort: string;
  toOutsideWindow: boolean;
  /** Остаток заявки группы за X (⟲); NULL — подставится 0 с оговоркой. */
  ost: number | null;
}

export function TransferEditorModal({
  opened,
  onClose,
  onOpenList,
  meta,
  prefill,
  onSubmit,
}: {
  opened: boolean;
  onClose: () => void;
  /** Ссылка «список и откаты» — форма полного списка пар месяца. */
  onOpenList: () => void;
  meta: TrfEditorMeta;
  /** Состав существующего черновика-исходящего (предзаполнение). */
  prefill: { base: number; delta: number } | null;
  onSubmit: (base: number, delta: number) => void;
}) {
  const [base, setBase] = useState("0");
  const [delta, setDelta] = useState("");
  const [errB, setErrB] = useState<string | null>(null);
  const [errD, setErrD] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (opened) {
      setBase(prefill ? numToInput(prefill.base) : "");
      setDelta(prefill ? numToInput(prefill.delta) : "");
      setErrB(null);
      setErrD(null);
      setVersion((v) => v + 1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, meta.group, meta.from]);

  const vb = base.trim() === "" ? null : parseNum(base);
  const vd = delta.trim() === "" ? null : parseNum(delta);
  const mass = vb != null && vd != null ? r2(vb + vd) : null;

  const submit = () => {
    const b = base.trim() === "" ? 0 : parseNum(base);
    const d = delta.trim() === "" ? 0 : parseNum(delta);
    if (b == null) {
      setErrB("Введите число (например 46681,06)");
      return;
    }
    if (d == null) {
      setErrD("Введите число (например +5000 или −5000)");
      return;
    }
    if (r2(b + d) <= 0) {
      setErrD("Итог должен быть больше 0 (перенос массы положителен; убрать черновик — маркер ●)");
      return;
    }
    onSubmit(b, d);
  };

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={`Перенос · ${meta.groupName} · ${meta.fromShort} → ${meta.toShort}`}
      {...MODAL_A11Y}
      size={400}
    >
      {/* портал Modal живёт вне .fp-screen — токены и локальные стили нужны внутри */}
      <div className="fp-screen">
      <Stack gap="sm">
        <div style={{ display: "flex", gap: 6, alignItems: "flex-end" }}>
          <TextInput
            key={`b-${version}`}
            style={{ flex: 1 }}
            label={
              <span>
                База, г{" "}
                <Text size="xs" c="dimmed" span inherit style={{ fontWeight: 400 }}>
                  (⟲ — текущий остаток заявки группы за {meta.fromShort})
                </Text>
              </span>
            }
            placeholder="0"
            inputMode="decimal"
            value={base}
            error={errB}
            onChange={(e) => {
              setBase(e.target.value);
              if (errB) setErrB(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                submit();
              }
            }}
          />
          <Button
            variant="default"
            title={
              meta.ost == null
                ? `Остатка заявки за ${meta.fromShort} нет — подставится 0`
                : `Подставить текущий остаток заявки группы за ${meta.fromShort}: ${fmt(meta.ost)} г`
            }
            onClick={() => {
              setBase(meta.ost == null ? "0" : numToInput(meta.ost));
              if (errB) setErrB(null);
            }}
          >
            ⟲
          </Button>
        </div>
        <TextInput
          key={`d-${version}`}
          label={
            <span>
              Плановый запуск, г{" "}
              <Text size="xs" c="dimmed" span inherit style={{ fontWeight: 400 }}>
                (со знаком ±)
              </Text>
            </span>
          }
          placeholder="например, +5 000"
          inputMode="decimal"
          value={delta}
          error={errD}
          onChange={(e) => {
            setDelta(e.target.value);
            if (errD) setErrD(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              submit();
            }
          }}
          data-autofocus
        />
        <div className="fp-prevsign">
          <span>
            = Перенос: <b>{mass == null ? "—" : fmt(mass)}</b>
          </span>
          <span>
            в {meta.fromShort}: <b>−{mass == null ? "—" : fmt(mass)}</b>
          </span>
          <span>
            в {meta.toShort}: <b>+{mass == null ? "—" : fmt(mass)}</b>
          </span>
        </div>
        {meta.toOutsideWindow && (
          <Alert color="orange" variant="light" p="xs">
            {meta.toShort} вне окна планирования: правка сохранится, но попадёт в витрину при
            следующем окне.
          </Alert>
        )}
        <Text size="xs" c="dimmed">
          Быстрый путь — клик по клетке «Перенос» и печать итога сразу (это и есть итог). Этот
          редактор — когда нужен состав «база ± запуск». В БД пишется итог-абсолют (в{" "}
          {meta.fromShort} минус, в {meta.toShort} плюс, конвенция ФД §4); состав попадает в
          комментарий черновика.
        </Text>
        <Group justify="space-between" gap="sm" style={{ flexWrap: "wrap" }}>
          <Button variant="subtle" size="compact-sm" onClick={onOpenList}>
            список и откаты
          </Button>
          <Group gap="sm">
            <Button variant="default" onClick={onClose}>
              Отменить
            </Button>
            <Button onClick={submit}>Записать черновик</Button>
          </Group>
        </Group>
      </Stack>
      </div>
    </Modal>
  );
}

// ─── Форма переноса: список пар месяца, откаты (FR-031), добавление ──────────

export interface TrfListItem {
  /** Ключ строки списка (id черновика либо ключ сохранённой пары). */
  key: string;
  from: string;
  to: string;
  mass: number;
  comp?: string;
  basis?: string;
  isDraft: boolean;
}

export interface TrfPendingCancel {
  from: string;
  to: string;
}

export function TransferListModal({
  opened,
  onClose,
  meta,
  currentFrom,
  list,
  pendingCancels,
  onSubmit,
  onRemoveDraft,
  onRevertSaved,
  onUncancel,
  onFromChange,
}: {
  opened: boolean;
  onClose: () => void;
  meta: { group: string; groupName: string; months: { key: string; label: string; short: string }[] };
  /** Месяц X, выбранный в селекте (список пар следует за ним). */
  currentFrom: string;
  list: TrfListItem[];
  /** Готовящиеся откаты сохранённых (FR-031) — видны с [Отменить откат]. */
  pendingCancels: TrfPendingCancel[];
  onSubmit: (from: string, mass: number, basis: string) => void;
  onRemoveDraft: (id: string) => void;
  onRevertSaved: (from: string, to: string) => void;
  onUncancel: (from: string, to: string) => void;
  /** Смена X в селекте — список пар следует за месяцем (состояние страницы). */
  onFromChange?: (from: string) => void;
}) {
  const [from, setFrom] = useState(currentFrom);
  const [mass, setMass] = useState("");
  const [basis, setBasis] = useState("");
  const [errM, setErrM] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (opened) {
      setFrom(currentFrom);
      setMass("");
      setBasis("");
      setErrM(null);
      setVersion((v) => v + 1);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, meta.group]);

  // X+1 — реальный следующий месяц календаря (даже вне окна: правка доступна,
  // предупреждение «X+1 вне окна» — ФД §8); страница пишет to = addMonths(from, 1)
  const to = addMonths(from, 1);
  const toShort = monthMeta(to).short;
  const toOutside = !meta.months.some((mo) => mo.key === to);
  const m = parseNum(mass.trim());

  const submit = () => {
    if (m == null || m <= 0) {
      setErrM("Введите положительное число");
      return;
    }
    setErrM(null);
    onSubmit(from, m, basis.trim());
  };

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={`Перенос объёма выпуска · ${meta.groupName}`}
      {...MODAL_A11Y}
      size={640}
    >
      {/* портал Modal живёт вне .fp-screen — токены и локальные стили нужны внутри */}
      <div className="fp-screen">
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          Итог переноса (итог-абсолют) из месяца X в X+1: в X — <b>минус</b>, в X+1 —{" "}
          <b>плюс</b> (конвенция ФД §4). Быстрый ввод итога — кликом по клетке таблицы;
          редактор «База ± Плановый запуск» — кнопкой ⋯; форма — полный список пар. Ключ правки —
          declared-input с двумя периодами (ось Р-8).
        </Text>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
          <Select
            key={`f-${version}`}
            label="Из месяца"
            data={meta.months.map((mo) => ({ value: mo.key, label: mo.label }))}
            value={from}
            onChange={(v) => {
              const nv = v ?? from;
              setFrom(nv);
              onFromChange?.(nv); // список пар следует за селектом (состояние страницы)
            }}
            allowDeselect={false}
          />
          <TextInput
            label="В месяц (следующий)"
            value={toShort}
            readOnly
            styles={{ input: { background: "var(--fp-svc-bg)" } }}
          />
        </div>
        <TextInput
          key={`m-${version}`}
          label={
            <span>
              Итог переноса, г <span style={{ color: "var(--fp-danger)" }}>*</span>{" "}
              <Text size="xs" c="dimmed" span inherit style={{ fontWeight: 400 }}>
                (положительное число — как в БД, итог-абсолют)
              </Text>
            </span>
          }
          placeholder="например, 85 000"
          inputMode="decimal"
          value={mass}
          error={errM}
          onChange={(e) => {
            setMass(e.target.value);
            if (errM) setErrM(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              submit();
            }
          }}
          data-autofocus
        />
        <Textarea
          label={
            <span>
              Основание{" "}
              <Text size="xs" c="dimmed" span inherit style={{ fontWeight: 400 }}>
                (необязательно при вводе — понадобится до «Сохранить», как у корректировок)
              </Text>
            </span>
          }
          placeholder="Причина переноса, с кем согласовано (можно оставить пустым)"
          value={basis}
          onChange={(e) => setBasis(e.target.value)}
        />
        <div className="fp-prevsign">
          <span>
            В месяце X: <b>−{m == null || m <= 0 ? "—" : fmt(m)}</b>
          </span>
          <span>
            В X+1: <b>+{m == null || m <= 0 ? "—" : fmt(m)}</b>
          </span>
        </div>
        {toOutside && (
          <Alert color="orange" variant="light" p="xs">
            {toShort} вне окна планирования: правка сохранится, но попадёт в витрину при
            следующем окне.
          </Alert>
        )}
        <div>
          <Text size="sm" fw={600} mb={4}>
            Существующие переносы этого месяца
          </Text>
          <table className="fp-mini">
            <thead>
              <tr>
                <th>Пара</th>
                <th style={{ textAlign: "right" }}>Масса</th>
                <th>Основание</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.length === 0 && pendingCancels.length === 0 && (
                <tr>
                  <td colSpan={4} style={{ color: "var(--fp-null)" }}>
                    — переносов нет
                  </td>
                </tr>
              )}
              {list.map((t) => {
                const fromShort = meta.months.find((mo) => mo.key === t.from)?.short ?? t.from.slice(2);
                const toShort2 = meta.months.find((mo) => mo.key === t.to)?.short ?? t.to.slice(2);
                return (
                  <tr key={t.key}>
                    <td>
                      {t.from === from
                        ? `из ${fromShort} в ${toShort2}`
                        : `в ${toShort2} из ${fromShort}`}
                    </td>
                    <td style={{ textAlign: "right" }}>
                      {t.from === from ? "−" : "+"}
                      {fmt(t.mass)}
                      {t.comp ? (
                        <span className="fp-mini-comp"> ({t.comp})</span>
                      ) : null}
                    </td>
                    <td>
                      {t.basis && t.basis.trim() ? (
                        t.basis
                      ) : (
                        <span style={{ color: "var(--fp-null)" }}>
                          — (понадобится до «Сохранить»)
                        </span>
                      )}
                      {t.isDraft && <span className="fp-tag-corr">черновик</span>}
                    </td>
                    <td>
                      {t.isDraft ? (
                        <Button
                          size="compact-xs"
                          variant="default"
                          onClick={() => onRemoveDraft(t.key)}
                        >
                          Убрать
                        </Button>
                      ) : (
                        <Button
                          size="compact-xs"
                          variant="default"
                          title="FR-031: откат — новая правка, обнуляющая эффект"
                          onClick={() => onRevertSaved(t.from, t.to)}
                        >
                          Откатить
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
              {pendingCancels.map((c) => {
                const fromShort = meta.months.find((mo) => mo.key === c.from)?.short ?? c.from.slice(2);
                const toShort2 = meta.months.find((mo) => mo.key === c.to)?.short ?? c.to.slice(2);
                return (
                  <tr key={`cancel-${c.from}-${c.to}`} className="fp-cancel-row">
                    <td>
                      из {fromShort} в {toShort2}
                    </td>
                    <td style={{ textAlign: "right" }}>откат (FR-031)</td>
                    <td colSpan={2}>
                      <span className="fp-tag-corr">черновик отката</span>{" "}
                      <Button
                        size="compact-xs"
                        variant="subtle"
                        onClick={() => onUncancel(c.from, c.to)}
                      >
                        Отменить откат
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <Group justify="space-between" gap="sm" style={{ flexWrap: "wrap" }}>
          <Text size="xs" c="dimmed">
            Черновик применяется к витрине сразу
          </Text>
          <Group gap="sm">
            <Button variant="default" onClick={onClose}>
              Закрыть
            </Button>
            <Button onClick={submit}>Добавить перенос</Button>
          </Group>
        </Group>
      </Stack>
      </div>
    </Modal>
  );
}
