// Диалоги записи входов (П.4, REQ-5): SaveModal — шаг 1 предпросмотр (правки
// старое→новое, основания, итоги до/после, сверка балансов) → шаг 2 подтверждение
// (поля оснований у безымянных — по желанию, 030/П.4; кнопка не блокируется
// пустым основанием) → POST /declared-inputs/load. StaleDialog / ConflictDialog —
// 409 ветки (I.13): «Обновить и переподтвердить» (черновики живы, повторный шаг 2)
// и «Начать новую пачку» (новый client_ref, шаг 1 заново). Mantine Modal:
// фокус-ловушка, Esc, возврат фокуса (чек-лист I.15).

import {
  Alert,
  Button,
  Group,
  Modal,
  Stack,
  Text,
  Textarea,
} from "@mantine/core";

import { balSignal, fmt, fmtC, type BalanceMonth } from "./formulas";
import { dateTimeShort, monthMeta } from "./months";
import type { FreshOperands, SaveRowInfo } from "./saveflow";

const MODAL_A11Y = {
  trapFocus: true,
  closeOnEscape: true,
  returnFocus: true,
  closeOnClickOutside: false,
} as const;

const KIND_LABEL: Record<SaveRowInfo["kind"], string> = {
  corr: "корректировка",
  trf: "перенос",
  cancel: "откат переноса",
};

/** Ключ строки предпросмотра: «Направление × Группа · Месяц» либо «Группа · X → X+1». */
function rowKeyLabel(r: SaveRowInfo, groupNameOf: (code: string) => string): string {
  const gn = groupNameOf(r.group);
  if (r.kind === "corr" && r.month != null && r.direction != null) {
    return `${r.direction} × ${gn} · ${monthMeta(r.month).label}`;
  }
  const from = r.from != null ? monthMeta(r.from).short : "?";
  const to = r.to != null ? monthMeta(r.to).short : "?";
  return `${gn} · ${from} → ${to}`;
}

/** Метка поля основания шага 2 (безымянный черновик). */
function basisFieldLabel(r: SaveRowInfo, groupNameOf: (code: string) => string): string {
  if (r.kind === "corr" && r.month != null && r.direction != null) {
    return `${r.direction} × ${groupNameOf(r.group)} · ${monthMeta(r.month).label}`;
  }
  const from = r.from != null ? monthMeta(r.from).short : "?";
  const to = r.to != null ? monthMeta(r.to).short : "?";
  return `${r.kind === "cancel" ? "откат переноса" : "перенос"} · ${groupNameOf(r.group)} · ${from} → ${to}`;
}

export interface SaveModalProps {
  opened: boolean;
  step: 1 | 2;
  onClose: () => void;
  onStepChange: (step: 1 | 2) => void;
  /** Развязанные строки пачки (сборщик saveflow.buildDeclaredBatch). */
  rows: SaveRowInfo[];
  /** Сборка невозможна (нет базиса/слепка, направление без кода) — шаг 2 закрыт. */
  blockReason: string | null;
  /** Балансы «до» (без черновиков) и «после» (с черновиками). */
  balances: { before: BalanceMonth[]; after: BalanceMonth[] };
  captureId: number;
  basisLabel: string;
  /** 034/П.3: родитель записи — «Версия» (vNN), поверх которой пишем. */
  parentLabel: string;
  groupNameOf: (code: string) => string;
  basisById: Record<string, string>;
  onBasisChange: (draftId: string, value: string) => void;
  /** 422 {detail} / сеть — показывается в модали, черновики живы. */
  error: string | null;
  saving: boolean;
  onSubmit: () => void;
}

export function SaveModal(props: SaveModalProps) {
  // 030/П.4: основание опционально — кнопка «Записать входы» не блокируется
  // пустыми основаниями (поля шага 2 остались, заполняются по желанию).
  const unnamed = props.rows.filter((r) => !r.basis.trim());

  return (
    <Modal
      opened={props.opened}
      onClose={props.onClose}
      title={`Сохранить входы — ${props.step === 1 ? "предпросмотр" : "подтверждение"}`}
      {...MODAL_A11Y}
      size={640}
    >
      {/* портал Modal живёт вне .fp-screen — токены и локальные стили нужны внутри */}
      <div className="fp-screen">
        <Stack gap="sm">
          <Text size="sm" c="dimmed">
            {/* 034/П.3 (REQ-3): терминология — «базис» только про эталон сравнения;
                «поверх чего пишем» — родитель записи (Версия), слово «базис» у
                основы записи из диалога убрано (живой дефект 15.12). */}
            Запись поверх слепка #{props.captureId} и версии {props.parentLabel} (родитель
            записи); создаётся новая версия плана — черновик; базис сравнения не меняется
            ({props.basisLabel}). Идемпотентность — client_ref отправки: повтор той же
            кнопки не плодит дублей.
          </Text>

          {props.step === 1 && <SavePreviewBody {...props} />}
          {props.step === 2 && (
            <>
              <Stack gap="xs">
                {unnamed.length > 0 ? (
                  <Text size="sm" fw={600}>
                    Основания ({unnamed.length}) — по желанию (030/П.4)
                  </Text>
                ) : (
                  <Text size="sm">
                    У всех правок есть основания. Подтверди запись входов ({props.rows.length}).
                  </Text>
                )}
                {unnamed.map((u, i) => (
                  <Textarea
                    key={u.draftId}
                    label={basisFieldLabel(u, props.groupNameOf)}
                    description="согласование с менеджером — попадёт в аудит (Р-7); заполни по желанию"
                    placeholder="С кем и когда согласовано, что именно"
                    value={props.basisById[u.draftId] ?? ""}
                    onChange={(e) => props.onBasisChange(u.draftId, e.target.value)}
                    data-autofocus={i === 0 ? true : undefined}
                    autosize
                    minRows={1}
                  />
                ))}
              </Stack>
              {props.blockReason && (
                <Alert color="red" p="xs">{props.blockReason}</Alert>
              )}
              {props.error && <Alert color="red" p="xs">{props.error}</Alert>}
            </>
          )}

          <Group justify="space-between" gap="sm" style={{ flexWrap: "wrap" }}>
            <Text size="xs" c="dimmed">
              Шаг {props.step} из 2 — {props.step === 1 ? "проверь правки" : "подтверждение"}
            </Text>
            <Group gap="sm">
              <Button
                variant="default"
                onClick={props.step === 1 ? props.onClose : () => props.onStepChange(1)}
              >
                {props.step === 1 ? "Отмена" : "Назад"}
              </Button>
              {props.step === 1 ? (
                <Button
                  disabled={props.blockReason != null || props.rows.length === 0}
                  onClick={() => props.onStepChange(2)}
                >
                  Перейти к подтверждению
                </Button>
              ) : (
                <Button
                  disabled={props.blockReason != null}
                  loading={props.saving}
                  onClick={props.onSubmit}
                >
                  Записать входы ({props.rows.length})
                </Button>
              )}
            </Group>
          </Group>
        </Stack>
      </div>
    </Modal>
  );
}

/** Тело шага 1: правки, итоги до/после, сверка балансов. */
function SavePreviewBody(props: SaveModalProps) {
  return (
    <>
      {props.blockReason && <Alert color="red" p="xs">{props.blockReason}</Alert>}
      <div>
        <Text size="sm" fw={600} mb={4}>
          Правки к сохранению ({props.rows.length})
        </Text>
        <table className="fp-mini">
          <thead>
            <tr>
              <th>Тип</th>
              <th>Ключ</th>
              <th style={{ textAlign: "right" }}>Было → станет</th>
              <th>Основание</th>
            </tr>
          </thead>
          <tbody>
            {props.rows.map((r) => (
              <tr key={r.draftId}>
                <td>
                  <span className={`fp-tag sv-${r.kind}`}>{KIND_LABEL[r.kind]}</span>
                </td>
                <td>
                  {rowKeyLabel(r, props.groupNameOf)}
                  {r.comp && <span className="fp-mini-comp"> ({r.comp})</span>}
                </td>
                <td style={{ textAlign: "right" }}>
                  {r.kind === "corr" ? ( // В5/П.9: корректировка — вывод 0 знаков
                    r.oldMass == null ? (
                      <span className="fp-old">—</span>
                    ) : (
                      <span className="fp-old">{fmtC(r.oldMass)}</span>
                    )
                  ) : r.oldMass == null ? (
                    <span className="fp-old">—</span>
                  ) : (
                    <span className="fp-old">{fmt(r.oldMass)}</span>
                  )}{" "}
                  → <b>{r.kind === "corr" ? fmtC(r.newMass) : fmt(r.newMass)}</b>
                </td>
                <td>{r.basis.trim() || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <Text size="sm" fw={600} mb={4}>
          Итоги до / после
        </Text>
        <table className="fp-mini">
          <thead>
            <tr>
              <th>Месяц</th>
              <th style={{ textAlign: "right" }}>План новый Σ (было)</th>
              <th style={{ textAlign: "right" }}>→ станет</th>
              <th style={{ textAlign: "right" }}>Плановый выпуск Σ (было)</th>
              <th style={{ textAlign: "right" }}>→ станет</th>
            </tr>
          </thead>
          <tbody>
            {props.balances.after.map((b, i) => {
              const before = props.balances.before[i];
              return (
                <tr key={b.month}>
                  <td>{monthMeta(b.month).label}</td>
                  <td style={{ textAlign: "right" }}>{fmt(before?.b1 ?? null)}</td>
                  <td style={{ textAlign: "right" }}>
                    <b>{fmt(b.b1)}</b>
                  </td>
                  <td style={{ textAlign: "right" }}>{fmt(before?.b2 ?? null)}</td>
                  <td style={{ textAlign: "right" }}>
                    <b>{fmt(b.b2)}</b>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div>
        <Text size="sm" fw={600} mb={4}>
          Сверка балансов (после правок)
        </Text>
        <table className="fp-mini">
          <thead>
            <tr>
              <th>Месяц</th>
              <th style={{ textAlign: "right" }}>Δ Заказы</th>
              <th style={{ textAlign: "right" }}>Δ Выпуск</th>
              <th style={{ textAlign: "right" }}>Расхождение</th>
              <th>Статус</th>
            </tr>
          </thead>
          <tbody>
            {props.balances.after.map((b) => {
              const s = balSignal(b);
              return (
                <tr key={b.month}>
                  <td>{monthMeta(b.month).label}</td>
                  <td style={{ textAlign: "right" }}>{fmt(b.d1)}</td>
                  <td style={{ textAlign: "right" }}>{fmt(b.d2)}</td>
                  <td style={{ textAlign: "right" }}>{fmt(b.div)}</td>
                  <td>
                    <span className={`fp-sig ${s.cls}`}>{s.label}</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <Text size="xs" c="dimmed" mt={4}>
          Расхождение ΔЗаказы − ΔВыпуск ожидаемо (ФД §4); градуация — визуальная,
          блокировки записи нет (Q3).
        </Text>
      </div>
    </>
  );
}

// ─── 409 stale_basis: свежие операнды, черновики живы, повторный шаг 2 ───────

export interface StaleDialogProps {
  opened: boolean;
  onClose: () => void;
  onConfirm: () => void;
  message: string;
  fresh: FreshOperands | null;
  /** 034/П.3: строка «Версия» (родитель записи) — Базис из диалога убран. */
  current: { captureId: number; versionLabel: string };
}

export function StaleDialog(props: StaleDialogProps) {
  const freshCapture = props.fresh?.capture ?? null;
  const freshBatch = props.fresh?.load_batch ?? null;
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="409 · свежая версия оси" {...MODAL_A11Y} size={480}>
      <div className="fp-screen">
        <Stack gap="sm">
          <Text size="sm">{props.message}</Text>
          <table className="fp-mini">
            <thead>
              <tr>
                <th />
                <th>Твоя витрина</th>
                <th>Свежий операнд</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Слепок</td>
                <td>#{props.current.captureId}</td>
                <td>
                  <b>
                    {freshCapture
                      ? `#${freshCapture.capture_id} (${dateTimeShort(freshCapture.as_of)})`
                      : "—"}
                  </b>
                </td>
              </tr>
              <tr>
                <td>Версия</td>
                <td>{props.current.versionLabel}</td>
                <td>
                  <b>{freshBatch ? `v${freshBatch.id}` : "—"}</b>
                </td>
              </tr>
            </tbody>
          </table>
          <Text size="xs" c="dimmed">
            {/* 034/П.3: кнопка называет, ЧТО обновится: «Версия» (родитель) и
                слепок; Базис — эталон сравнения — выбирается руками и не
                переключается (живой дефект 15.12: «создалась версия базиса»). */}
            «Обновить Версию и переподтвердить»: черновики сохранятся, витрина
            пересчитается от свежего снимка (Версия и слепок переключатся, Базис —
            эталон сравнения — останется), подтверждение (шаг 2) откроется заново.
          </Text>
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={props.onClose}>
              Отмена
            </Button>
            <Button onClick={props.onConfirm}>Обновить Версию и переподтвердить</Button>
          </Group>
        </Stack>
      </div>
    </Modal>
  );
}

// ─── 409 client_ref_conflict: новая пачка, шаг 1 заново ─────────────────────

export interface ConflictDialogProps {
  opened: boolean;
  onClose: () => void;
  onConfirm: () => void;
  message: string;
}

export function ConflictDialog(props: ConflictDialogProps) {
  return (
    <Modal opened={props.opened} onClose={props.onClose} title="409 · конфликт пачки" {...MODAL_A11Y} size={460}>
      <div className="fp-screen">
        <Stack gap="sm">
          <Text size="sm">{props.message}</Text>
          <Text size="xs" c="dimmed">
            Пачка с этим client_ref уже записана другим составом: идемпотентность не
            сработала — тот же ключ, другое тело. «Начать новую пачку» — повторная
            отправка тех же черновиков с новым client_ref (шаг 1 заново).
          </Text>
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={props.onClose}>
              Отмена
            </Button>
            <Button onClick={props.onConfirm}>Начать новую пачку</Button>
          </Group>
        </Stack>
      </div>
    </Modal>
  );
}
