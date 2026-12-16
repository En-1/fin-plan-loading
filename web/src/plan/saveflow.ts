// Сборка пачки declared-входов и версии плана (П.4 «Запись входов» + П.6 окна 027
// «Сохранить» пишет входы, затем версию) и маппинг ответов POST на состояния
// экрана. ЧИСТЫЙ модуль: без DOM и API — node:test. Конвенции:
//
//  - «Сохранить» = ДВЕ записи одним ключом отправки: пачка входов
//    (POST /declared-inputs/load), затем версия плана (POST /planning/versions) —
//    client_ref один на обе: повтор кнопки идемпотентен на каждой (входы —
//    существующая пачка, версия — существующая версия), дублей нет;
//  - откаты сохранённых переносов несут reverts_batch_id (П.6, закрытие backlog
//    25.11): батч отменяемых записей, когда все откаты пачки бьют один батч
//    (поле 019 одно на пачку; разнобатчевые откаты остаются на 0-массе —
//    семантика отмены работает и без следа аудита);
//
//  - корректировка = строка с РАВНЫМИ периодами (period = request_period = X);
//  - перенос = строка с ПАРОЙ периодов Р-8: request_period = X (исходящий,
//    минус в клетке X), period = X+1 (приходящий, плюс); масса — ИТОГ-АБСОЛЮТ > 0,
//    состав «база ± запуск» — в комментарии (в регистре комментарий = external_ref);
//  - откат сохранённого переноса (FR-031) = отменяющая запись того же полного
//    ключа с массой 0: клетка возвращается к базису (нет переноса);
//  - client_ref (uuid) — один на пачку: повтор тем же ключом и телом идемпотентен,
//    тот же ключ с другим телом — 409 client_ref_conflict;
//  - полный ключ Р-8 = (period, request_period, direction_code, analytic_group):
//    парсер 019 отвергает дубли в пачке. Коллизия «откат + черновик того же
//    ключа» развязывается здесь — черновиком: его строка сама перепишет
//    действующее значение ключа, промежуточный ноль не нужен (семантика
//    черновика: витрина до записи уже показывает черновик, не откат).
//
// Направление у переносов — групповая правка: код словаря «Итого» (агрегатный
// сентинел); перенос поверх СОХРАНЁННОГО пишется тем же кодом направления, что
// у сохранённого, — иначе в регистре появился бы ВТОРОЙ ключ, а не правка.

import type {
  DeclaredLoadPayload,
  DeclaredRowIn,
  PlanVersionIn,
  ReleasePlanSnapshot,
} from "../api.ts";
import type { Drafts } from "./drafts.ts";
import { correctionValue, type ManualInputs } from "./formulas.ts";

/** Свежие операнды из 409 stale_basis (writer.py: fresh_capture/fresh_load_batch). */
export interface FreshOperands {
  capture?: { capture_id: number; as_of: string; grain: string } | null;
  load_batch?: { id: number; loaded_at: string; param_year: number; param_plan_kind: string } | null;
}

/** Выбор экрана операндов (селекты «Версия»/«Слепок») — вход/выход stale-ветки.
 *  034/П.2: «Базис» (эталон) в выборе НЕ участвует — руками и навсегда до
 *  смены: stale-диалог не может молча подменить выбранную сущность (живой
 *  дефект 15.12: запись v28 понесла basis 27 при выбранном v26). */
export interface ScreenSelection {
  versionId: number | null;
  captureId: number | null;
}

/** 034/П.2 (наследие 032/П.4): применить fresh_operands из 409 — «ВЕРСИЯ»
 *  (родитель записи: load_batch.id ответа) и слепок переключаются на
 *  ЗНАЧЕНИЯ ОТВЕТА; «Базис» (эталон) НЕ трогается — выбирается руками и не
 *  автопереключается (живой дефект 15.12: stale молча подменил эталон).
 *  Пачка пересоберётся от свежего снимка: строки Р-3 несут РОДИТЕЛЯ,
 *  метка пары — эталон; повтор шага 2 уйдёт по свежим операндам — цикл 409
 *  разомкнут (кейс «базис v26/v27 одной оси»: Базис остаётся v26, Версия
 *  переключается на v27 — запись проходит без повторного 409).
 *  Чужеродная форма ответа (числа нет) НЕ применяется: витрина перечитается с
 *  прежним выбором — как до 032; сервер при повторе честно вернёт 409 снова. */
export function applyFreshOperands(
  selection: ScreenSelection,
  fresh: FreshOperands | null,
): ScreenSelection {
  if (!fresh || typeof fresh !== "object") return selection;
  const version = typeof fresh.load_batch?.id === "number" ? fresh.load_batch.id : null;
  const capture =
    typeof fresh.capture?.capture_id === "number" ? fresh.capture.capture_id : null;
  if (version == null && capture == null) return selection;
  return {
    versionId: version ?? selection.versionId,
    captureId: capture ?? selection.captureId,
  };
}

// ─── 035: селект «Версии» — чистые правила экрана (П.2/П.3/П.4/П.5) ──────────

/** Заголовок экранной записи (структурное подмножество BasisVersionItem):
 *  файловые версии заголовка не имеют — поля NULL. */
export interface VersionEntryLite {
  load_batch_id: number;
  plan_version_id: number | null;
  plan_identity: string | null;
}

/** 035/П.3 (REQ-3): режим записи = производная (базис, версия) — СЛЕПОК НЕ
 *  участвует (строгость v8 «слепок = основе версии → корректировка» снята
 *  решением 16.12): выбранная версия с identity — «Корректировка №X»
 *  (запись — новая версия ТОГО ЖЕ плана: входы последней версии + текущие
 *  черновики), «— новая»/файловая (без identity) — «Новый план» (identity
 *  сгенерирует сервер). Бейдж КОРОТКИЙ (035/П.6: полный текст — тултип). */
export function modeOfVersion(v: VersionEntryLite | null): {
  isCorrection: boolean;
  text: string;
  identity: string | null;
} {
  if (v?.plan_identity) {
    return {
      isCorrection: true,
      text: `Корректировка №${v.plan_version_id}`,
      identity: v.plan_identity,
    };
  }
  return { isCorrection: false, text: "Новый план", identity: null };
}

/** 035/П.2/П.4 (REQ-2/REQ-4): параметры среза снимка по селекту «Версии»:
 *  выбранная версия — scoped-выдача ЕЁ входов (version_batch_id), «— новая» —
 *  ЧИСТЫЙ ЛИСТ (version_is_new — набор версии НЕ воспроизводится); дефолт
 *  (селект не трогали) — оба отсутствуют: сервер сам берёт «последнюю
 *  сохранённую под базисом» (нет версий → «— новая»). */
export function versionScopeParams(
  userPicked: boolean,
  versionId: number | null,
): { version_batch_id?: number; version_is_new?: boolean } {
  if (!userPicked) return {};
  if (versionId == null) return { version_is_new: true };
  return { version_batch_id: versionId };
}

/** 035/П.4 (REQ-2): родитель записи («поверх чего пишем», основа stale-409):
 *  выбранная «Версия»; у «— новой» — последний батч ЦЕПОЧКИ под базисом
 *  (versionsUnder[0]), при её отсутствии — свежий эталон оси (versions[0]:
 *  список базисов отфильтрован до согласованных/файловых — черновики скрыты,
 *  035/П.1, прежний «топ оси» из него не собирается). Экранная запись несёт
 *  родителя ВСЕГДА (бриф 034/П.2). */
export function parentForNewVersion(
  effectiveVersionId: number | null,
  versionsUnder: { load_batch_id: number }[] | null | undefined,
  versions: { load_batch_id: number }[] | null | undefined,
): number | null {
  if (effectiveVersionId != null) return effectiveVersionId;
  return versionsUnder?.[0]?.load_batch_id ?? versions?.[0]?.load_batch_id ?? null;
}

/** Код направления для групповой правки-переноса (сентинел словаря, миграция 0003). */
export const TRANSFER_DIRECTION_CODE = "Итого";

/** Масса пачки: строкой с 3 знаками — масштаб часть контракта мер (NUMERIC(18,3)). */
export function fmtMassG(v: number): string {
  return v.toFixed(3);
}


/** Составляющие детерминированного client_ref (034/П.6, backlog 09.12):
 *  эталон, слепок, РОДИТЕЛЬ, состав строк пачки, комментарий версии. */
export interface ClientRefComponents {
  basisBatchId: number;
  captureId: number;
  parentBatchId: number | null;
  rows: DeclaredRowIn[];
  comment: string | null;
}

/** 128-битный дедуп-хеш (FNV-1a 64 ×2): синхронный и доступен вне secure
 *  context — crypto.subtle на http-интрасети нет (как randomUUID у uuid-ключа).
 *  Двух независимых 64-битных хешей достаточно: объём отправок мал, коллизия
 *  означала бы ложный «идемпотентный повтор» ЧУЖОГО тела (теоретически). */
function fnv1a64(parts: string[]): bigint {
  let h = 0xcbf29ce484222325n;
  for (const part of parts) {
    for (let i = 0; i < part.length; i++) {
      h ^= BigInt(part.charCodeAt(i));
      h = (h * 0x100000001b3n) & 0xffffffffffffffffn;
    }
    h ^= 0x1fn;
    h = (h * 0x100000001b3n) & 0xffffffffffffffffn;
  }
  return h;
}

/** Детерминированный client_ref (034/П.6): «Сохранить» без изменений —
 *  ТОТ ЖЕ ключ → сервер _resolve_existing отдаёт существующие записи (200,
 *  дублей нет, живой дефект 09.12 v1/v2 за 24 сек); изменение любой
 *  составляющей → новый ключ → новая запись. Строки сортируются по полному
 *  ключу: порядок сборки пачки не меняет ключа (детерминизм). */
export function deterministicClientRef(c: ClientRefComponents): string {
  const rows = [...c.rows].sort((a, b) =>
    [a.period, a.request_period, a.direction_code, a.analytic_group_code].join("|") <
    [b.period, b.request_period, b.direction_code, b.analytic_group_code].join("|")
      ? -1
      : 1,
  );
  const parts = [
    "scr",
    String(c.basisBatchId),
    String(c.captureId),
    c.parentBatchId == null ? "-" : String(c.parentBatchId),
    c.comment ?? "-",
    ...rows.map((r) =>
      [
        r.period,
        r.request_period,
        r.direction_code,
        r.analytic_group_code,
        r.mass_g,
        r.external_ref,
      ].join("|"),
    ),
  ];
  const a = fnv1a64(parts).toString(16).padStart(16, "0");
  const b = fnv1a64([...parts].reverse()).toString(16).padStart(16, "0");
  return `scr-${a}${b}`.slice(0, 64);
}

/** 034/П.6: комментарий версии — СТАБИЛЕН: он в составе детерминированного
 *  client_ref, а номер принятой пачки известен только после первой записи —
 *  с номером повтор без изменений менял бы ключ и плодил бы дубли (09.12). */
export const VERSION_COMMENT = "Версия из экрана после входов";
/** Русская плюрализация числа строк баннера: 1 строка / 2 строки / 5 строк. */
export function ruPlural(n: number, one: string, few: string, many: string): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
  return many;
}

// ─── Строка предпросмотра (шаг 1) и сборка пачки ────────────────────────────

/** Строка предпросмотра «Сохранить»: одна записываемая строка пачки. */
export interface SaveRowInfo {
  kind: "corr" | "trf" | "cancel";
  /** id черновика-источника — ключ полей оснований шага 2. */
  draftId: string;
  /** Направление (имя витрины) — только у корректировки. */
  direction?: string;
  group: string;
  /** Месяц корректировки либо пара переноса X → X+1. */
  month?: string;
  from?: string;
  to?: string;
  /** Было (сохранённое значение ключа; null — правки не было). */
  oldMass: number | null;
  /** Станет: значение черновика (откат — 0). */
  newMass: number;
  /** Действующее основание (черновика либо из шага 2). */
  basis: string;
  /** Состав «база ± запуск» — у переноса из редактора. */
  comp?: string;
}

export interface BuildBatchArgs {
  drafts: Drafts;
  /** Снимок операндов: capture_id, эталон (basis.selected) и сохранённые переносы. */
  snapshot: ReleasePlanSnapshot;
  /** 034/П.2: родитель записи — версия оси, поверх которой пишем; строки Р-3
   *  несут ЕГО (stale-проверка строк 019 — по основе записи; метка пары пачки
   *  остаётся ЭТАЛОНОМ — scoped-семантика 032 не меняется). */
  parentBatchId: number;
  /** Сохранённые declared-входы (снимок) — «было» предпросмотра. */
  savedManual: ManualInputs;
  /** Имя направления витрины → код dict_plan_direction (model.vitrineDirectionCode). */
  directionCodeOf: (vitrineName: string) => string | null;
  /** Основания шага 2 по id черновика (draft.basis сильнее). */
  basisById: Record<string, string>;
  /** 034/П.6 (REQ-6): null — ключ ДЕТЕРМИНИРОВАН от операндов и строк пачки
   *  (эталон, слепок, родитель, состав строк, комментарий версии): повторное
   *  «Сохранить» без изменений даёт ТОТ ЖЕ ключ → сервер _resolve_existing
   *  возвращает существующие записи (200, дублей нет — живой дефект 09.12).
   *  Строка — явный ключ (тесты, не-экранные вызывающие). */
  clientRef: string | null;
  /** 034/П.6: конфликт-разворот («Начать новую пачку») — та же пачка с НОВЫМ
   *  ключом: nonce суффиксуется к детерминированному ключу. */
  refNonce?: number;
}

export type BuiltBatch =
  | { ok: true; rows: SaveRowInfo[]; payload: DeclaredLoadPayload }
  | { ok: false; error: string };

/** Полный ключ Р-8 строки пачки (дубль — парсер 019 отвергает). */
function fullKey(period: string, requestPeriod: string, code: string, group: string): string {
  return `${period}|${requestPeriod}|${code}|${group}`;
}

const basisOf = (d: { id: string; basis?: string }, map: Record<string, string>): string =>
  (d.basis ?? map[d.id] ?? "").trim();

/** Собрать пачку DeclaredRowIn из черновиков: развязка дублей ключа — черновик
 *  замещает откат того же ключа; порядок строк: корректировки, откаты, переносы. */
export function buildDeclaredBatch(args: BuildBatchArgs): BuiltBatch {
  const { drafts, snapshot, savedManual, directionCodeOf, basisById, clientRef, parentBatchId, refNonce = 0 } = args;
  const cap = snapshot.snapshot;
  if (!cap) return { ok: false, error: "слепок-основа не сформирован — запись входов невозможна" };
  const basisSel = snapshot.basis.selected;
  if (!basisSel) {
    // В12/П.4 (026): человекочитаемое сообщение вместо технического текста
    // («базис не выбран — запись входов требует версию плана-базиса»).
    return {
      ok: false,
      error:
        "Базис не создан: скачайте шаблон с меткой текущего слепка и загрузите план — после этого правки можно сохранять",
    };
  }
  if (!parentBatchId) {
    // 034/П.2: экранные записи несут родителя ВСЕГДА (бриф). Эталон приходит из
    // выдачи версий оси — «оси нет» здесь невозможно, guard — защита типов.
    return { ok: false, error: "нет версии-родителя — запись поверх оси невозможна" };
  }

  // Код направления и батч сохранённого переноса полного ключа: правка/откат
  // обязаны писать ТУТ же — иначе в регистре второй ключ, а не правка первого;
  // батч — для reverts_batch_id отменяющей пачки (П.6, backlog 25.11).
  const savedTrfCode = new Map<string, string>();
  const savedTrfBatch = new Map<string, number>();
  for (const t of snapshot.transfers) {
    const key = `${t.analytic_group_code}|${t.request_period}|${t.period}`;
    savedTrfCode.set(key, t.direction_code);
    savedTrfBatch.set(key, t.batch_id);
  }
  const revertedBatches = new Set<number>();
  const savedTrfMass = new Map<string, number>();
  for (const t of savedManual.transfers) {
    savedTrfMass.set(`${t.group}|${t.from}|${t.to}`, t.mass);
  }

  const rows: SaveRowInfo[] = [];
  const payloadRows: DeclaredRowIn[] = [];
  const keyIndex = new Map<string, number>();

  /** Добавить строку; коллизия полного ключа — ПОСЛЕДНИЙ замещает (перенос
   *  поверх отката того же ключа: запись сама перепишет значение, «0» не нужен). */
  const addRow = (key: string, info: SaveRowInfo, row: DeclaredRowIn): void => {
    const at = keyIndex.get(key);
    if (at != null) {
      rows[at] = info;
      payloadRows[at] = row;
      return;
    }
    keyIndex.set(key, rows.length);
    rows.push(info);
    payloadRows.push(row);
  };

  for (const d of drafts.corrections) {
    const code = directionCodeOf(d.direction);
    if (code == null) {
      return {
        ok: false,
        error: `направление «${d.direction}» без кода справочника — правка не записывается (соответствие каналов и dict_plan_direction)`,
      };
    }
    const basis = basisOf(d, basisById);
    const saved = correctionValue(savedManual, d.direction, d.group, d.month);
    addRow(
      fullKey(d.month, d.month, code, d.group),
      {
        kind: "corr",
        draftId: d.id,
        direction: d.direction,
        group: d.group,
        month: d.month,
        oldMass: saved?.value ?? null,
        newMass: d.value,
        basis,
      },
      {
        period: d.month,
        request_period: d.month,
        direction_code: code,
        analytic_group_code: d.group,
        mass_g: fmtMassG(d.value),
        origin: "manual",
        capture_id: cap.capture_id,
        load_batch_id: parentBatchId,
        external_ref: basis,
      },
    );
  }

  for (const c of drafts.cancels) {
    const trfKey = `${c.group}|${c.from}|${c.to}`;
    const code = savedTrfCode.get(trfKey);
    if (code == null) {
      return {
        ok: false,
        error: `откат переноса ${c.group} ${c.from}→${c.to}: сохранённый перенос не найден в снимке — полный ключ не собирается`,
      };
    }
    const basis = basisOf(c, basisById);
    const reverted = savedTrfBatch.get(trfKey);
    if (reverted != null) revertedBatches.add(reverted);
    addRow(
      fullKey(c.to, c.from, code, c.group),
      {
        kind: "cancel",
        draftId: c.id,
        group: c.group,
        from: c.from,
        to: c.to,
        oldMass: savedTrfMass.get(trfKey) ?? null,
        newMass: 0,
        basis,
      },
      {
        period: c.to,
        request_period: c.from,
        direction_code: code,
        analytic_group_code: c.group,
        mass_g: "0.000",
        origin: "manual",
        capture_id: cap.capture_id,
        load_batch_id: parentBatchId,
        external_ref: basis,
      },
    );
  }

  for (const t of drafts.transfers) {
    if (t.mass <= 0) {
      return {
        ok: false,
        error: `перенос ${t.group} ${t.from}→${t.to}: итог-абсолют должен быть больше 0`,
      };
    }
    const trfKey = `${t.group}|${t.from}|${t.to}`;
    const code = savedTrfCode.get(trfKey) ?? TRANSFER_DIRECTION_CODE;
    const basis = basisOf(t, basisById);
    const comp = (t.comp ?? "").trim();
    // состав «база ± запуск» — в комментарии: в регистре он живёт в external_ref
    // рядом с основанием (Р-7); тултипы стр. 2 читают его оттуда же.
    const external = comp ? `${basis} · ${comp}` : basis;
    addRow(
      fullKey(t.to, t.from, code, t.group),
      {
        kind: "trf",
        draftId: t.id,
        group: t.group,
        from: t.from,
        to: t.to,
        oldMass: savedTrfMass.get(trfKey) ?? null,
        newMass: t.mass,
        basis,
        comp: comp || undefined,
      },
      {
        period: t.to,
        request_period: t.from,
        direction_code: code,
        analytic_group_code: t.group,
        mass_g: fmtMassG(t.mass),
        origin: "manual",
        capture_id: cap.capture_id,
        load_batch_id: parentBatchId,
        external_ref: external,
      },
    );
  }

  if (payloadRows.length === 0) {
    return { ok: false, error: "пачка пуста — нечего записывать" };
  }
  // 032/П.1 (REQ-1): метка формирования — пара (ЭТАЛОН, слепок) экрана.
  // cap/basisSel выше не-null (иначе сборка отказала) — пара всегда полная:
  // полуметка с экрана невозможна, серверное 422 «пришли обе или ни одной» —
  // защита других клиентов. 034/П.2: метка остаётся ЭТАЛОНОМ (scoped-выдача
  // 032 не меняется); строки Р-3 выше несут РОДИТЕЛЯ записи — основу оси
  // (stale-проверка строк 019 охраняет «поверх чего пишем», не эталон).
  // 034/П.6 (REQ-6): ключ отправки — детерминированный от (эталон, слепок,
  // родитель, состав строк, комментарий версии): повторное «Сохранить» без
  // изменений даёт ТОТ ЖЕ ключ → 200 существующей записи, дубля нет; смена
  // любой составляющей (в т.ч. stale-переключение родителя из 409) — новый
  // ключ (серверный цикл 034 ждёт именно новый ключ при новом родителе).
  // refNonce — суффикс конфликт-разворота: та же пачка, новый ключ.
  const ref =
    (clientRef ??
      deterministicClientRef({
        basisBatchId: basisSel.load_batch_id,
        captureId: cap.capture_id,
        parentBatchId,
        rows: payloadRows,
        comment: VERSION_COMMENT,
      })) + (refNonce > 0 ? `-n${refNonce}` : "");
  const payload: DeclaredLoadPayload = {
    client_ref: ref,
    rows: payloadRows,
    basis_batch_id: basisSel.load_batch_id,
    capture_id: cap.capture_id,
  };
  // Откаты — след аудита (reverts_batch_id): поле одно на пачку, ставится когда
  // все откаты отменяют записи ОДНОГО батча; разнобатчевые откаты остаются на
  // 0-массе (отмена действует и без следа — Q7-семантика 024).
  if (revertedBatches.size === 1) payload.reverts_batch_id = [...revertedBatches][0];
  return { ok: true, rows, payload };
}

// ─── Маппинг ответов POST на состояния экрана (I.12/I.13) ───────────────────

/** Исход записи: 200 (создано/повтор) | 409 stale | 409 conflict | 422/сеть. */
export type SaveOutcome =
  | { kind: "accepted"; accepted: { batch_id: number; created: boolean; row_count: number; loaded_at: string } }
  | { kind: "stale"; message: string }
  | { kind: "conflict"; message: string }
  | { kind: "rejected"; message: string };

/** Что сделать экрану по исходу записи. */
export interface SaveFlowPlan {
  flow: "idle" | "saving" | "saved" | "stale" | "conflict";
  /** Баннер (saved/stale/conflict) — текст с числом строк/причиной. */
  banner: string | null;
  /** Ошибка в модали подтверждения (422 {detail} / сеть) — черновики живы. */
  modalError: string | null;
  /** Погасить черновики (сток очищается) — только на успехе. */
  clearDrafts: boolean;
  /** Перечитать снимок операндов — витрина пересчитается на свежих входах. */
  reloadSnapshot: boolean;
}

export function mapSaveOutcome(o: SaveOutcome): SaveFlowPlan {
  switch (o.kind) {
    case "accepted": {
      const n = o.accepted.row_count;
      const rows = `${n} ${ruPlural(n, "строка", "строки", "строк")}`;
      return {
        flow: "saved",
        banner: o.accepted.created
          ? `Входы записаны: ${rows}, пачка #${o.accepted.batch_id}. Витрина пересчитана на свежем снимке.`
          : `Входы уже записаны: ${rows}, пачка #${o.accepted.batch_id} от ${o.accepted.loaded_at.replace("T", " ").slice(0, 16)} — повтор того же client_ref, дубля нет.`,
        modalError: null,
        clearDrafts: true,
        reloadSnapshot: true,
      };
    }
    case "stale":
      return {
        flow: "stale",
        // 035/П.5: кнопка «Обновить Версию и переподтвердить» применяет fresh_operands
        // И доводит запись до конца автоматом — баннер называет это действие.
        banner: `Слепок-основа или версия оси сменились: ${o.message} «Обновить Версию и переподтвердить» применит свежие операнды и доведёт запись до конца — черновики живы.`,
        modalError: null,
        clearDrafts: false,
        reloadSnapshot: false,
      };
    case "conflict":
      return {
        flow: "conflict",
        banner: `Конфликт записи: ${o.message}`,
        modalError: null,
        clearDrafts: false,
        reloadSnapshot: false,
      };
    case "rejected":
      return {
        flow: "idle",
        banner: null,
        modalError: o.message,
        clearDrafts: false,
        reloadSnapshot: false,
      };
  }
}

// ─── П.6 (окно 027): версия плана после записи входов ───────────────────────

export interface BuildPlanVersionArgs {
  /** Снимок, на котором подтвердили (до перечитывания): его слепок/базис —
   *  операнды-ссылки версии. */
  snapshot: ReleasePlanSnapshot;
  /** Батч только что записанной пачки входов — входит в набор входов версии
   *  (воспроизведение = операнды подтверждения + новая пачка). */
  acceptedBatchId: number;
  /** Замки месяцев окна (true = месяц ОТКРЫТ, канон 026) — режим расчёта записи. */
  locks: boolean[];
  /** Месяц отнесения остатков (ключ месяца) либо null — режим расчёта записи. */
  ostAssign: string | null;
  /** Ключ отправки — тот же, что у пачки: одна отправка, один client_ref. */
  clientRef: string;
  /** 034/П.2: родитель записи — версия оси, поверх которой пишем (основа
   *  stale-409); экранные записи несут всегда. */
  parentBatchId: number | null;
  /** 028/П.5 (REQ-5): identity корректируемого плана — запись в режиме
   *  «Корректировка: план №X (слепок N)» создаёт НОВУЮ ВЕРСИЮ того же плана.
   *  null — «Новый план»: identity сгенерирует сервер (как до 028). Режим
   *  выбирает экран: слепок = основе выбранного базиса с plan_identity. */
  planIdentity?: string | null;
}

export type BuiltPlanVersion =
  | { ok: true; payload: PlanVersionIn }
  | { ok: false; error: string };

/** Собрать тело POST /planning/versions: операнды-ссылки + срез записи.
 *
 * Чисел плана здесь НЕТ: итог (План новый, Плановый выпуск) считает СЕРВЕР от
 * операндов — фронт присылает только ссылки и режим расчёта (месяцы/замки/
 * отнесение остатков), как витрина, на которой подтвердили. `plan_identity`:
 * null — «Новый план», identity корректируемого плана (028/П.5) — новая версия
 * ТОГО ЖЕ плана (слепок = основе выбранного базиса, статус роли не играет).
 */
export function buildPlanVersionPayload(args: BuildPlanVersionArgs): BuiltPlanVersion {
  const { snapshot, acceptedBatchId, locks, ostAssign, clientRef, planIdentity, parentBatchId } = args;
  if (!clientRef) return { ok: false, error: "версия без client_ref" };
  const cap = snapshot.snapshot;
  if (!cap) return { ok: false, error: "слепок-основа не сформирован — запись версии невозможна" };
  const months = snapshot.window;
  if (locks.length !== months.length) {
    return {
      ok: false,
      error: `замки (${locks.length}) не совпадают с окном записи (${months.length}) — снимок устарел`,
    };
  }
  // Набор входов версии (035/П.4 — состав ОТ ЦЕПОЧКИ): батчи действующих строк
  // снимка + новая пачка (строки старых батчей по тем же ключам перекрываются
  // max(batch_id) ВНУТРИ набора — как в наборе записи). После 035 действующие
  // строки снимка — scoped-выдача от ВЫБРАННОЙ ВЕРСИИ (version_batch_id: входы
  // пачек её записи + правки «между планами» текущей пары) — запись в
  // корректировке несёт ВСЕ накопленные правки (живой дефект 6). Идемпотентность
  // 027 жива: набор входов в детерминированный client_ref не входит (ключ —
  // операнды + строки пачки + комментарий).
  const batchIds = new Set<number>([acceptedBatchId]);
  for (const row of snapshot.declared_current) batchIds.add(row.batch_id);
  for (const t of snapshot.transfers) batchIds.add(t.batch_id);
  return {
    ok: true,
    payload: {
      client_ref: clientRef,
      capture_id: cap.capture_id,
      basis_batch_id: snapshot.basis.selected?.load_batch_id ?? null,
      parent_batch_id: parentBatchId,
      declared_batch_ids: [...batchIds].sort((a, b) => a - b),
      months: [...months],
      locks: [...locks],
      ost_assign: ostAssign,
      // 028/П.5: пустая строка — NULL, не «»: сервер ждёт identity либо NULL,
      // «» слала бы невалидный ключ (канон БД — NULL/строка).
      plan_identity: planIdentity || null,
      // 034/П.6: комментарий СТАБИЛЕН (без #пачки): client_ref детерминирован от
      // него, а номер пачки известен только после первой записи — с номером
      // повтор без изменений менял бы ключ и плодил бы дубли (дефект 09.12).
      comment: VERSION_COMMENT,
    },
  };
}

/** Сводка записанной версии для баннера «Сохранить». */
export interface PlanVersionBannerInfo {
  version_id: number;
  created: boolean;
  row_count: number;
  created_at: string;
}

/** Хвост баннера успеха: версия записана / уже существует (идемпотентный повтор).
 *  Строки плана — обе части (заказы + выпуск): селект базиса различает по статусу. */
export function versionBanner(v: PlanVersionBannerInfo): string {
  const rows = `${v.row_count} ${ruPlural(v.row_count, "строка", "строки", "строк")}`;
  return v.created
    ? `Версия плана записана: №${v.version_id} (${rows}, черновик).`
    : `Версия плана уже существует: №${v.version_id} от ${v.created_at
        .replace("T", " ")
        .slice(0, 16)} — повтор той же отправки, дубля нет.`;
}
