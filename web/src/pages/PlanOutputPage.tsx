import {
  Alert,
  Button,
  Group,
  Loader,
  Modal,
  Paper,
  Stack,
  Text,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useLocalStorage } from "@mantine/hooks";
import { IconAlertCircle, IconRefresh } from "@tabler/icons-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  getDeclaredAudit,
  getReleasePlan,
  postDeclaredLoad,
  postPlanVersion,
  postPlanVersionApprove,
  type PlanVersionAccepted,
  downloadPlanTemplate,
  DeclaredConflictError,
  type ReleasePlanSnapshot,
} from "../api";
import { exportPlanExcel } from "../plan/exportExcel";
import { BalancePanel } from "../plan/BalancePanel";
import { CmpTable } from "../plan/CmpTable";
import { buildTransferDraft, correctionValue, fmt, r2, signedG, type ManualInputs } from "../plan/formulas";
import "../plan/screen.css";
import {
  buildScreenModel,
  CODE_TO_VITRINE,
  computeVitrine,
  draftBase,
  vitrineDirectionCode,
  type ScreenModel,
} from "../plan/model";
import { addMonths, dateShort, defaultLocks, defaultVisibleMonths, defaultWindowStart, monthMeta } from "../plan/months";
import { OrdersTable } from "../plan/OrdersTable";
import { OutputTable } from "../plan/OutputTable";
import { PlanToolbar } from "../plan/Toolbar";
import {
  canApproveDraft,
  captureSelectOptions,
  NEW_VERSION_VALUE,
  pickUnsavedFormation,
  PLAN_STATUS_AGREED,
  snapshotCaptureList,
  versionHasFresher,
  versionListOptions,
  versionSelectOptions,
  type FreshVersionEntry,
} from "../plan/toolbarOptions";
import type { EditingCell } from "../plan/InputCells";
import {
  applyTransferClear,
  attachAuditBasis,
  cancelSavedTransfer,
  draftCount,
  effectiveManual,
  EMPTY_DRAFTS,
  putCorrectionDraft,
  putReorderPair,
  putTransferDraft,
  removeCancelDraft,
  removeCorrectionDraft,
  removeOutgoingTransferDraft,
  removeTransferDraft,
  savedTransferMass,
  type AuditBasisItem,
  type Drafts,
} from "../plan/drafts";
import {
  CorrectionFormModal,
  TransferEditorModal,
  TransferListModal,
  type TrfListItem,
} from "../plan/dialogs";
import {
  buildDeclaredBatch,
  buildPlanVersionPayload,
  mapSaveOutcome,
  modeOfVersion,
  parentForNewVersion,
  versionBanner,
  versionScopeParams,
  applyFreshOperands,
  type FreshOperands,
  type SaveOutcome,
} from "../plan/saveflow";
import { ConflictDialog, SaveModal, StaleDialog } from "../plan/SaveDialogs";

/** Клетка корректировки (таблица заказов). */
type CorrKey = { direction: string; group: string; mi: number };
/** Клетка переноса (таблица выпуска): правка X → X+1. */
type TrfKey = { group: string; mi: number };

/** DEV-ONLY: мок слоя данных (фикстуры прототипа 023) — включается флагом
 *  localStorage «fp_mock_screen=1»; в прод-сборке ветка вырезается (import.meta.env.DEV). */
async function fetchSnapshot(
  params: {
    start?: string;
    horizon: number;
    basis_batch_id?: number;
    capture_id?: number;
    /** 035/П.2/П.4: селект «Версии» — scoped-выдача входов от записи цепочки
     *  (version_batch_id), «— новая» — чистый лист (version_is_new). */
    version_batch_id?: number;
    version_is_new?: boolean;
  },
): Promise<ReleasePlanSnapshot> {
  if (import.meta.env.DEV && localStorage.getItem("fp_mock_screen") === "1") {
    const { mockReleasePlan } = await import("../plan/mock");
    return mockReleasePlan(params);
  }
  return getReleasePlan({ ...params, horizon: params.horizon });
}

/** DEV-ONLY: мок аудита (основания сохранённых входов для тултипов стр. 2). */
async function fetchAuditBasis(monthsList: string[]): Promise<AuditBasisItem[]> {
  if (import.meta.env.DEV && localStorage.getItem("fp_mock_screen") === "1") {
    const { mockDeclaredAudit } = await import("../plan/mock");
    return mockDeclaredAudit(monthsList);
  }
  const calls = monthsList.flatMap((m) => [
    getDeclaredAudit({ period: m, limit: 1000 }),
    getDeclaredAudit({ request_period: m, limit: 1000 }),
  ]);
  const results = await Promise.all(calls);
  return results.flatMap((r) => r.items);
}

/** Состояния записи входов (хвост I.12): триггеры — П.4 (REQ-5), каркас — здесь. */
type SaveFlow = "idle" | "saving" | "saved" | "stale" | "conflict";

function SaveFlowBanner({
  flow,
  message,
  onRefresh,
  onNewBatch,
  onDismiss,
}: {
  flow: SaveFlow;
  message: string | null;
  onRefresh: () => void;
  onNewBatch: () => void;
  onDismiss: () => void;
}) {
  if (flow === "stale") {
    return (
      <div className="fp-banner stale">
        <span>
          ⚠ {message ?? "Слепок-основа или версия оси сменились: подтверди правки на свежем снимке (черновики живы)."}
        </span>
        <span className="grow" />
        <Button size="xs" variant="light" onClick={onRefresh}>
          Обновить и переподтвердить
        </Button>
      </div>
    );
  }
  if (flow === "conflict") {
    return (
      <div className="fp-banner stale">
        <span>⚠ {message ?? "Конфликт записи: такая пачка уже записана другим сеансом."}</span>
        <span className="grow" />
        <Button size="xs" variant="light" onClick={onNewBatch}>
          Начать новую пачку
        </Button>
      </div>
    );
  }
  if (flow === "saved") {
    return (
      <div className="fp-banner ok">
        <span>✓ {message ?? "Входы записаны. Витрина пересчитана на свежем снимке."}</span>
        <span className="grow" />
        <Button size="xs" variant="subtle" onClick={onDismiss}>
          Закрыть
        </Button>
      </div>
    );
  }
  return null; // idle/saving — спиннер на кнопке «Сохранить»
}

/** Экран «План выпуска» (Э2-1, REQ-3): стр. 1 «Планирование» (заказы + выпуск +
 *  контроль балансов) и стр. 2 «Сравнение итогов». Данные — согласованный снимок
 *  операндов GET /planning/release-plan; формулы — клиент (REQ-4); черновики —
 *  стор П.3 (живой пересчёт), запись пачкой — П.4 (REQ-5). */
export default function PlanOutputPage() {
  // ── параметры среза (тулбар) ──
  const [start, setStart] = useState<string | null>(null); // null = прошлый месяц (В1: окно данных = прошлый + 3)
  const [horizon, setHorizon] = useState(4);
  const [basisId, setBasisId] = useState<number | null>(null); // null = последняя версия
  // 028/П.3: слепок-основа витрины (null = последний); сервер среза — 027 П.5.
  const [captureId, setCaptureId] = useState<number | null>(null);
  // 028/П.4: пользователь трогал селект базиса — автодефолт «последний
  // согласованный» больше не включается (ручной выбор версии приоритетнее).
  const [userPickedBasis, setUserPickedBasis] = useState(false);
  // 028/П.6: идёт согласование (спиннер кнопки).
  const [approving, setApproving] = useState(false);
  const [snapshot, setSnapshot] = useState<ReleasePlanSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  // ── UI-состояние витрины ──
  const [tab, setTab] = useState<"plan" | "cmp">("plan");
  const [selectedOverride, setSelectedOverride] = useState<number[] | null>(null);
  const [lockOverrides, setLockOverrides] = useState<Record<string, boolean>>({});
  const [ostCutOverride, setOstCutOverride] = useState<number | null>(null);
  const [filters, setFilters] = useState({ pod: false, silver: false });
  // 038/П.5: блок «Выпуск» скрыт по умолчанию; состояние кнопки — в браузере
  // (К2: ключ в стиле `fin_plan_navbar_rail`, App.tsx).
  const [showRelease, setShowRelease] = useLocalStorage<boolean>({
    key: "fin_plan_release_block",
    defaultValue: false,
  });

  // ── ввод (П.3): черновики, инлайн-клетка, диалоги ──
  const [drafts, setDrafts] = useState<Drafts>(EMPTY_DRAFTS);
  const [editing, setEditing] = useState<EditingCell | null>(null);
  const [corrForm, setCorrForm] = useState<CorrKey | null>(null);
  const [trfEd, setTrfEd] = useState<TrfKey | null>(null);
  const [trfForm, setTrfForm] = useState<TrfKey | null>(null);
  const [trfFormFrom, setTrfFormFrom] = useState<string | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  /** 033/П.7 (REQ-7г): confirm-диалог «Согласовать» — статус и эталон меняются
   *  одним кликом, подтверждение ДО вызова (образец — reset-модал ниже). */
  const [approveOpen, setApproveOpen] = useState(false);
  /** Основания сохранённых входов (GET /audit, фон) — тултипы стр. 2 и формы. */
  const [auditItems, setAuditItems] = useState<AuditBasisItem[]>([]);
  const [saveFlow, setSaveFlow] = useState<SaveFlow>("idle"); // триггеры — П.4

  // ── запись входов (П.4, REQ-5): «Сохранить» → диалог-подтверждение → POST ──
  const [saveOpen, setSaveOpen] = useState(false);
  /** 034/П.6: конфликт-nonce — суффикс детерминированного client_ref при
   *  «Начать новую пачку» (та же пачка, НОВЫЙ ключ); 0 — базовый ключ. */
  const [refNonce, setRefNonce] = useState(0);
  /** 034/П.1: «Версия» — рабочая версия под эталоном (родитель записи):
   *  null — «— новая (чистый лист)». Выбор ручной; дефолт — последняя
   *  сохранённая под эталоном (см. effectiveVersionId). */
  const [versionId, setVersionId] = useState<number | null>(null);
  /** Пользователь трогал селект «Версия» (или stale-ответ его переключил) —
   *  автодефолт «последняя сохранённая» больше не включается. */
  const [userPickedVersion, setUserPickedVersion] = useState(false);
  /** Основания шага 2 по id черновика (draft.basis сильнее — заполнен формой ввода). */
  const [basisById, setBasisById] = useState<Record<string, string>>({});
  /** 422 {detail} / сеть — показывается в модали подтверждения. */
  const [saveError, setSaveError] = useState<string | null>(null);
  /** Текст баннера состояния (saved/stale/conflict) — с числом строк/причиной. */
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  const [staleOpen, setStaleOpen] = useState(false);
  const [staleFresh, setStaleFresh] = useState<FreshOperands | null>(null);
  /** 035/П.5: число АВТО-доисполнений записи после 409 — максимум ОДИН цикл
   *  (повторный 409 — живая гонка — оставляет ручное подтверждение). */
  const [staleCycles, setStaleCycles] = useState(0);
  const [conflictOpen, setConflictOpen] = useState(false);

  const handleBasisChange = useCallback((id: number | null) => {
    setUserPickedBasis(true); // 028/П.4: ручной выбор приоритетнее автодефолта
    setBasisId(id);
    // 035/П.2 (REQ-2): смена базиса — ЧИСТЫЙ СТАРТ (решения 16.12: чистый старт
    // — только «— новая» или смена базиса): черновики стейта гасятся; «Версия» —
    // по дефолт-правилу (последняя сохранённая под новым базисом — scoped
    // считает сервер: селект не передаётся), слепок — последний (дефолт).
    // Режим «Корректировка №X»/«Новый план» — производная (базис, версия).
    setUserPickedVersion(false);
    setVersionId(null);
    setCaptureId(null);
    setDrafts(EMPTY_DRAFTS);
    setBasisById({});
  }, []);

  /** 035/П.2/П.3 (REQ-2/REQ-3): выбор «Версии» — ручной; слепок за версией
   *  НЕ следует (входы читаются от ВЕРСИИ — version_batch_id, не от пары:
   *  слепок — факт, своя ось; строгость v8 снята решением 16.12). «— новая» —
   *  ЧИСТЫЙ ЛИСТ: черновики стейта гасятся (живой дефект 3c); выбор версии
   *  черновики НЕ гасит (правки живут своей цепочкой). */
  const handleVersionChange = useCallback((id: number | null) => {
    setUserPickedVersion(true);
    setVersionId(id);
    if (id == null) {
      setDrafts(EMPTY_DRAFTS);
      setBasisById({});
    }
  }, []);

  /** 032/П.3 (REQ-3) → 035/П.2: переход к несохранённому формированию ОДНИМ
   *  кликом — селекты базиса/слепка на пару индикатора; «Версия» — по
   *  дефолт-правилу (последняя сохранённая под базисом пары). Смена базиса
   *  парой — чистый старт (черновики гасятся); смена только слепка — НЕ гасит
   *  (035/П.3: слепок-факт). Витрина перечитается (deps reload), таблицы
   *  показывают входы пары (серверная семантика, фронт не фильтрует). */
  const handleJumpToFormation = useCallback(
    (f: { basis_batch_id: number; capture_id: number }) => {
      setUserPickedBasis(true); // явный выбор — автодефолт «последний согласованный» не включается
      if (basisId !== f.basis_batch_id) {
        setDrafts(EMPTY_DRAFTS);
        setBasisById({});
      }
      setBasisId(f.basis_batch_id);
      setCaptureId(f.capture_id);
      setUserPickedVersion(false);
      setVersionId(null);
      setReloadTick((t) => t + 1); // пара может совпадать с текущими значениями стейта — перечитать принудительно
    },
    [basisId],
  );

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchSnapshot({
        start: start ?? defaultWindowStart(),
        horizon,
        basis_batch_id: basisId ?? undefined,
        capture_id: captureId ?? undefined,
        // 035/П.2/П.4 (REQ-2/REQ-4): селект «Версии» управляет scoped-выдачей
        // входов СЕРВЕРОМ (versionScopeParams): выбранная версия — её входы,
        // «— новая» — чистый лист, дефолт — «последняя сохранённая под базисом».
        ...versionScopeParams(userPickedVersion, versionId),
      });
      setSnapshot(data);
      // Смена окна — производные состояния к дефолтам (выбор/замки/месяц отнесения
      // остатков — В10: первый открытый); черновики НЕ сбрасываются (ФД §8: stale/смена
      // окна — черновики живы).
      setSelectedOverride(null);
      setOstCutOverride(null);
      setEditing(null);
      setCorrForm(null);
      setTrfEd(null);
      setTrfForm(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [start, horizon, basisId, captureId, userPickedVersion, versionId]);

  useEffect(() => {
    void reload();
  }, [reload, reloadTick]);

  // 028/П.4 (REQ-4, чек-лист 34): дефолт базиса — ПОСЛЕДНИЙ СОГЛАСОВАННЫЙ.
  // Сервер при basis_batch_id=null отдаёт свежую версию (может быть черновик);
  // пока пользователь не трогал селект — догоняем выбор до последнего
  // согласованного (согласованных нет — остаётся серверный дефолт).
  useEffect(() => {
    if (!snapshot || userPickedBasis || basisId != null) return;
    const approved = snapshot.basis.versions.find((v) => v.plan_status === PLAN_STATUS_AGREED);
    if (!approved) return;
    if (snapshot.basis.selected?.load_batch_id !== approved.load_batch_id) {
      setBasisId(approved.load_batch_id);
    }
  }, [snapshot, userPickedBasis, basisId]);

  // фон: основания действующих входов (аудит) — по месяцам окна, «свежими первыми»
  useEffect(() => {
    if (!snapshot) return;
    let alive = true;
    setAuditItems([]);
    fetchAuditBasis(snapshot.window)
      .then((items) => {
        if (alive) setAuditItems(items);
      })
      .catch((e) => {
        // не гейтит экран: тултипы стр. 2 покажут только черновики с основанием
        console.debug("аудит недоступен — основания сохранённых входов не показаны", e);
      });
    return () => {
      alive = false;
    };
  }, [snapshot]);

  const months = snapshot?.window ?? [];
  // П.1 (026): единая семантика замков на всех слоях — true = месяц ОТКРЫТ
  // (defaultLocks months.ts; таблицы/формулы/чипы трактуют так же). Страница
  // замок сама не вычисляет: дефолт из defaultLocks (закрыто всё ≤ текущего),
  // ручной override поверх. Дефект 30.11 — окт/ноя открыты вместо дек/янв —
  // был именно самостоятельным вычислением с обратной семантикой.
  const defLocks = useMemo(() => defaultLocks(months), [months]);
  const locks = useMemo(
    () => months.map((m, i) => lockOverrides[m] ?? defLocks[i]),
    [months, lockOverrides, defLocks],
  );
  // В1: видимые колонки по умолчанию — текущий месяц + 2 (месяцы окна ≥ текущего);
  // прошлый месяц остаётся в данных, без колонки (включается чипом).
  const selected = useMemo(
    () => (selectedOverride ? selectedOverride : defaultVisibleMonths(months)),
    [selectedOverride, months],
  );
  // В10: месяц отнесения остатков — по умолчанию первый открытый месяц (В2: вся
  // сумма остатков входит в плановый выпуск только этого месяца).
  const ostCut = useMemo(() => {
    if (ostCutOverride != null) return ostCutOverride;
    const fo = locks.indexOf(true);
    return fo >= 0 ? fo : 0;
  }, [ostCutOverride, locks]);

  const model: ScreenModel | null = useMemo(
    () => (snapshot ? buildScreenModel(snapshot) : null),
    [snapshot],
  );
  const vitrine = useMemo(
    () => (model ? computeVitrine(model, drafts, locks, months[ostCut] ?? null) : null),
    [model, drafts, locks, months, ostCut],
  );
  /** Сохранённые входы с основаниями (аудит) — тултипы стр. 2, форма переноса. */
  const savedWithBasis = useMemo(
    () => (model ? attachAuditBasis(model.savedManual, auditItems, CODE_TO_VITRINE) : null),
    [model, auditItems],
  );
  const effManual = useMemo(
    () => (savedWithBasis ? effectiveManual(savedWithBasis, drafts) : null),
    [savedWithBasis, drafts],
  );
  /** 034/П.1: действующая «Версия» — ручной выбор (versionId) либо дефолт
   *  «последняя сохранённая» под эталоном (versions_under[0]; нет сохранённых —
   *  «— новая»). После записи дефолт подхватывает НОВУЮ последнюю (сброс в
   *  submitSave), после stale — значение ответа (userPickedVersion=true). */
  const effectiveVersionId = useMemo(() => {
    if (userPickedVersion) return versionId;
    return snapshot?.basis.versions_under[0]?.load_batch_id ?? null;
  }, [userPickedVersion, versionId, snapshot]);
  /** 034/П.2 → 035/П.4: родитель записи («поверх чего пишем», основа stale-409)
   *  — выбранная «Версия»; у «— новой» — последний батч ЦЕПОЧКИ под базисом
   *  (versions_under[0]), при отсутствии — свежий эталон оси (versions[0]:
   *  список отфильтрован до согласованных/файловых — черновики скрыты,
   *  035/П.1, прежний «топ оси» из него не собирается). Экранная запись несёт
   *  родителя ВСЕГДА (бриф 034/П.2); эталон может быть старым согласованным
   *  (живой кейс v26/v27 15.12). */
  const parentForWrite = useMemo(
    () =>
      parentForNewVersion(
        effectiveVersionId,
        snapshot?.basis.versions_under,
        snapshot?.basis.versions,
      ),
    [effectiveVersionId, snapshot],
  );
  /** Витрина БЕЗ черновиков — «до» предпросмотра «Сохранить» (итоги до/после). */
  const vitrineSaved = useMemo(
    () => (model ? computeVitrine(model, EMPTY_DRAFTS, locks, months[ostCut] ?? null) : null),
    [model, locks, months, ostCut],
  );
  /** Пачка записи (предпросмотр + payload): сборка развязывает дубли полного
   *  ключа (откат + черновик того же ключа) и несёт операнды снимка (Р-3). */
  const built = useMemo(() => {
    if (!saveOpen || !model || !snapshot) return null;
    return buildDeclaredBatch({
      drafts,
      snapshot,
      savedManual: model.savedManual,
      directionCodeOf: vitrineDirectionCode,
      basisById,
      // 034/П.6: null — ключ ДЕТЕРМИНИРОВАН от операндов и строк пачки: повтор
      // «Сохранить» без изменений — тот же ключ (200 существующей, дублей
      // нет); refNonce — конфликт-разворот («Начать новую пачку»).
      clientRef: null,
      refNonce,
      // 034/П.2: строки Р-3 несут родителя записи — основу оси (stale-409).
      parentBatchId: parentForWrite ?? 0,
    });
  }, [saveOpen, model, snapshot, drafts, basisById, refNonce, parentForWrite]);

  const todayShort = snapshot?.snapshot ? dateShort(snapshot.snapshot.as_of).slice(0, 5) : "";
  const basisLabel = snapshot?.basis.selected ? `v${snapshot.basis.selected.load_batch_id}` : "—";
  // 034/П.3: родитель записи для диалогов — «Версия» (vNN), поверх которой пишем.
  const parentLabel = parentForWrite != null ? `v${parentForWrite}` : "—";
  // В8/П.7: дата «Изм от …» стр. 2 — as_of базисной версии; базиса нет — пусто.
  const basisAsOfShort = snapshot?.basis.selected?.as_of
    ? dateShort(snapshot.basis.selected.as_of).slice(0, 5)
    : "";
  // 028/П.4/П.6 → 034: экранная запись выбранной «ВЕРСИИ» (статус/identity/№)
  // — «Согласовать» действует на неё; ищется под эталоном, а после
  // stale-переключения — как свежая версия оси (выдача versions).
  const selVersion = useMemo(() => {
    if (effectiveVersionId == null || !snapshot) return null;
    return (
      snapshot.basis.versions_under.find((v) => v.load_batch_id === effectiveVersionId) ??
      snapshot.basis.versions.find((v) => v.load_batch_id === effectiveVersionId) ??
      null
    );
  }, [snapshot, effectiveVersionId]);
  /** 036/П.2 (REQ-3): мягкая точка «есть свежая версия» — в versions_under
   *  есть версии свежее выбранной (индикатор, не блокер, ничего не меняет). */
  const versionFresh = useMemo(
    () => versionHasFresher(snapshot?.basis.versions_under ?? [], effectiveVersionId),
    [snapshot, effectiveVersionId],
  );
  // 028/П.5 (REQ-5) → 035/П.3: режим записи = производная (базис, версия),
  // слепок НЕ участвует (строгость v8 «слепок = основе версии → корректировка»
  // снята решением 16.12): выбранная версия с identity — «Корректировка №X»
  // («Сохранить» запишет НОВУЮ ВЕРСИЮ того же плана — входы последней версии +
  // текущие черновики, накопление корректировок); «— новая» и файловая версия
  // (без identity) — «Новый план». Бейдж — КОРОТКИЙ (035/П.6: полный текст —
  // тултип тулбара).
  const modeInfo = useMemo(() => modeOfVersion(selVersion), [selVersion]);
  // 034/П.5 (REQ-5): состав слепок-списка — последний + слепок выбранной
  // «Версии» + ещё (итого ≤5) с датой слепка позже даты базиса (эталона);
  // дата эталона — as_of ?? loaded_at (файловые as_of несут не все).
  const captureList = useMemo(
    () =>
      snapshot
        ? snapshotCaptureList(snapshot.captures, {
            basisAsOf: snapshot.basis.selected
              ? snapshot.basis.selected.as_of ?? snapshot.basis.selected.loaded_at.slice(0, 10)
              : null,
            versionCaptureId: selVersion?.capture_id ?? null,
          })
        : [],
    [snapshot, selVersion],
  );
  const captureOptions = useMemo(() => captureSelectOptions(captureList), [captureList]);
  // 034/П.1: опции «Базиса» — версии планов оси (вкл. черновики).
  const basisOptions = useMemo(
    () => (snapshot ? versionSelectOptions(snapshot.basis.versions) : []),
    [snapshot],
  );
  // 034/П.1 → 035/П.5: опции «Версии» — «— новая» + версии под эталоном
  // (+действующая после stale-переключения — синтез из выдачи оси либо из
  // fresh_operands 409: свежая версия может быть ЧЕРНОВИКОМ под чужим базисом,
  // в списке оси её нет (035/П.1 фильтрует черновики) — без синтеза селект
  // показал бы пусто после применения).
  const freshEntry = useMemo<FreshVersionEntry | null>(
    () =>
      staleFresh?.load_batch
        ? {
            load_batch_id: staleFresh.load_batch.id,
            loaded_at: staleFresh.load_batch.loaded_at,
          }
        : null,
    [staleFresh],
  );
  const versionOptions = useMemo(
    () =>
      snapshot
        ? versionListOptions(
            snapshot.basis.versions_under,
            effectiveVersionId,
            snapshot.basis.versions,
            freshEntry,
          )
        : [],
    [snapshot, effectiveVersionId, freshEntry],
  );
  const versionValue =
    effectiveVersionId == null ? NEW_VERSION_VALUE : String(effectiveVersionId);
  /** 032/П.3 (REQ-3): несохранённое формирование — ДРУГОЕ, не текущее: на своём
   *  стоим (scoped-выдача 032/П.2 уже показывает его входы), индикатор ведёт к
   *  чужой паре с правками «между планами». Текущее — по факту снимка, не по
   *  UI-состоянию селектов (basisId=null = «последняя» ≠ выбранный факт). */
  const unsavedFormation = useMemo(
    () =>
      snapshot
        ? pickUnsavedFormation(snapshot.unsaved_formations, {
            basis: snapshot.basis.selected?.load_batch_id ?? null,
            capture: snapshot.snapshot?.capture_id ?? null,
          })
        : null,
    [snapshot],
  );
  const draftsN = draftCount(drafts);

  const toast = (message: string) => {
    notifications.show({ message, color: "gray", autoClose: 2600 });
  };

  const toggleMonth = (mi: number) => {
    setSelectedOverride((prev) => {
      const base = prev ?? selected;
      if (base.includes(mi)) {
        if (base.length <= 1) {
          toast("Оставь хотя бы один месяц");
          return base;
        }
        return base.filter((i) => i !== mi);
      }
      return [...base, mi].sort((a, b) => a - b);
    });
  };

  const toggleLock = (mi: number) => {
    const key = months[mi];
    setLockOverrides((prev) => ({ ...prev, [key]: !locks[mi] }));
    notifications.show({
      message: `${monthMeta(key).label}: ${!locks[mi] ? "открыт для ввода" : "закрыт для ввода"}${!locks[mi] ? " — колонки «Коррект ручная» появились" : " — колонки ввода скрыты, ЕщеЗаяв = 0"}`,
      color: "gray",
      autoClose: 2600,
    });
  };

  // ── инлайн-ввод:_commit/cancel (клетка знает ключ, стор — страница) ──

  const commitCorr = (key: CorrKey, v: number) => {
    setEditing(null);
    // 036/П.3 (REQ-5): черновик, равный сохранённому значению клетки, гасится
    // (правка «вернул как было»: записи нет, счётчик не растёт).
    const saved = model ? draftBase(model, key.direction, key.group, months[key.mi]) : null;
    setDrafts((d) =>
      putCorrectionDraft(
        d,
        {
          direction: key.direction,
          group: key.group,
          month: months[key.mi],
          value: v,
        },
        saved,
      ),
    );
    toast(
      saved != null && r2(saved) === r2(v)
        ? `Значение = сохранённому (${fmt(v)}) — черновик погашен, записи нет`
        : `Черновик: ${key.direction} × ${model?.groupName.get(key.group) ?? key.group} = ${fmt(v)} · ` +
            "основание понадобится при «Сохранить» (⋯ — форма)",
    );
  };

  const commitTrf = (key: TrfKey, v: number) => {
    setEditing(null);
    const from = months[key.mi];
    const to = addMonths(from, 1);
    const savedMass = savedTransferMass(model?.savedManual, key.group, from, to);
    // 038/П.7 (Р.3, вариант Б): ввод 0 = убрать перенос — четыре исхода таблицы Р.3;
    // строкой переноса 0 в пачку не уходит, откат FR-031 не создаётся.
    if (v === 0) {
      const res = applyTransferClear(drafts, model?.savedManual, key.group, from, to);
      if (res.drafts !== drafts) setDrafts(res.drafts);
      toast(
        res.outcome === "cleared_draft"
          ? "Черновик переноса снят: переноса нет"
          : res.outcome === "restored_saved"
            ? `Черновик снят — перенос возвращён к сохранённому (${fmt(savedMass)})`
            : res.outcome === "saved_only"
              ? "Сохранённый перенос с экрана не убрать: сервер не принимает нулевой перенос"
              : "Переноса не было",
      );
      return;
    }
    setDrafts((d) =>
      putTransferDraft(
        d,
        {
          group: key.group,
          from,
          to,
          mass: v,
          base: 0,
          delta: v,
          comp: "",
        },
        savedMass,
      ),
    );
    toast(
      savedMass != null && r2(savedMass) === r2(v)
        ? `Итог переноса = сохранённому (${fmt(v)}) — черновик погашен, записи нет`
        : `Черновик переноса (итог): ${model?.groupName.get(key.group) ?? key.group} ` +
            `${from.slice(2)} → ${to.slice(2)} · ${fmt(v)} г (${signedG(-v)} в ${monthMeta(from).short}, ${signedG(v)} в ${monthMeta(to).short})` +
            (months.includes(to) ? "" : ` · ${monthMeta(to).short} вне окна`) +
            " · основание — до «Сохранить»",
    );
  };

  const revertCorr = (key: CorrKey) => {
    setDrafts((d) => removeCorrectionDraft(d, key.direction, key.group, months[key.mi]));
    toast("Черновик откачен к прежнему значению");
  };

  /** 030/П.3: кнопка ± «выровнять перезаказ» (031/П.6: прежде ⟲) на ЕщеЗаяв < 0 — пара черновиков
   *  X: +|Ez| (обнуляет дефицит) / X+1: −|Ez|. Значения — поверх ДЕЙСТВУЮЩИХ
   *  корректировок строки (замещение, как ручной ввод); основание не требуется
   *  (П.4). Доступность X+1 (в окне и открыт) гарантирует кнопка в таблице. */
  const commitReorder = (key: CorrKey) => {
    if (!vitrine) return;
    const per = vitrine.rowCalc.get(`${key.direction}|${key.group}`);
    if (!per) return;
    const ezX = per[key.mi]?.ez ?? 0;
    const n = Math.abs(ezX);
    if (n <= 0) return;
    const monthX = months[key.mi];
    const monthX1 = addMonths(monthX, 1);
    const miX1 = months.indexOf(monthX1);
    setDrafts((d) =>
      putReorderPair(d, {
        direction: key.direction,
        group: key.group,
        monthX,
        monthX1,
        deficit: n,
        kmX: per[key.mi]?.km ?? null,
        kmX1: miX1 >= 0 ? (per[miX1]?.km ?? null) : null,
      }),
    );
    toast(
      `Перезаказ выровнен: пара черновиков +${fmt(n)} ${monthMeta(monthX).short} /` +
        ` −${fmt(n)} ${monthMeta(monthX1).short} (${key.direction} ×` +
        ` ${model?.groupName.get(key.group) ?? key.group}) · ЕщеЗаяв = 0`,
    );
  };

  const revertTrf = (key: TrfKey) => {
    setDrafts((d) => removeOutgoingTransferDraft(d, key.group, months[key.mi]));
    toast("Черновик переноса (исходящий) убран");
  };

  // ── диалоги ──

  const openCorrForm = (key: CorrKey) => {
    setEditing(null);
    setCorrForm(key);
  };
  const openTrfEditor = (key: TrfKey) => {
    setEditing(null);
    setTrfEd(key);
  };
  const openTrfForm = (key: TrfKey) => {
    setEditing(null);
    setTrfEd(null);
    setTrfForm(key);
    setTrfFormFrom(months[key.mi]);
  };

  const submitCorrForm = (key: CorrKey, v: number, basis: string) => {
    setCorrForm(null);
    // 036/П.3 (REQ-5): равное сохранённому значение — черновик гасится.
    const saved = model ? draftBase(model, key.direction, key.group, months[key.mi]) : null;
    setDrafts((d) =>
      putCorrectionDraft(
        d,
        {
          direction: key.direction,
          group: key.group,
          month: months[key.mi],
          value: v,
          basis,
        },
        saved,
      ),
    );
    toast(
      saved != null && r2(saved) === r2(v)
        ? `Значение = сохранённому (${fmt(v)}) — черновик погашен, записи нет`
        : `Черновик корректировки записан (с основанием): ${key.direction} × ` +
            `${model?.groupName.get(key.group) ?? key.group}`,
    );
  };

  const submitTrfEditor = (key: TrfKey, base: number, delta: number) => {
    const t = buildTransferDraft(base, delta); // итог 0 легален (038/П.7): 0 = убрать перенос
    if (t.mass === 0) {
      setTrfEd(null);
      commitTrf(key, 0); // то же правило Р.3, что и ввод 0 в клетке
      return;
    }
    const from = months[key.mi];
    const to = addMonths(from, 1);
    setDrafts((d) =>
      putTransferDraft(
        d,
        {
          group: key.group,
          from,
          to,
          mass: t.mass,
          comp: t.comp,
          base,
          delta,
        },
        savedTransferMass(model?.savedManual, key.group, from, to),
      ),
    );
    setTrfEd(null);
    toast(`Черновик переноса: ${t.comp} = ${fmt(t.mass)} · ${from.slice(2)} → ${to.slice(2)}`);
  };

  const submitTrfList = (group: string, from: string, mass: number, basis: string) => {
    const to = addMonths(from, 1);
    setDrafts((d) =>
      putTransferDraft(
        d,
        { group, from, to, mass, basis, base: 0, delta: mass, comp: "" },
        savedTransferMass(model?.savedManual, group, from, to),
      ),
    );
    setTrfForm(null);
    toast(
      `Черновик переноса: ${from.slice(2)} → ${to.slice(2)} (${signedG(-mass)} / ${signedG(mass)})`,
    );
  };

  // ── «Сохранить» (П.4, REQ-5): шаг 1 предпросмотр → шаг 2 основания → POST ──

  const handleSave = useCallback(() => {
    if (draftsN === 0) return;
    // 034/П.6: ключ не генерируется — он детерминирован от операндов и строк
    // (сборка built): повтор той же пачки без изменений — ТОТ ЖЕ ключ
    // (идемпотентность, 200 существующей записи; дублей нет).
    setRefNonce(0); // новая попытка — от базового детерминированного ключа
    setStaleCycles(0); // 035/П.5: новая попытка записи — авто-доисполнение доступно
    setStaleFresh(null); // свежесть прошлого 409 больше не нужна (синтез опций)
    setSaveError(null);
    setSaveOpen(true); // 035/П.5: диалог подтверждения СРАЗУ со снимком сверки
  }, [draftsN]);

  /** 035/П.5 (REQ-5): запись — ОДИН хвост для кнопки «Записать» и
   *  stale-автоцикла: собрать пачку входов и версию от ЗАДАННОГО снимка
   *  (родитель/identity переданы параметрами — автоцикл считает их от свежего
   *  снимка ДО рендера, штатный путь — от мемо), POST /declared-inputs/load и
   *  POST /planning/versions одним client_ref (повтор — 200 обеих, дублей
   *  нет), разбор исхода. 409 — ветки stale/conflict (диалоги; код приходит и
   *  от записи версии — разбор общий), 422/сеть — {detail} в модали (черновики
   *  живы), успех — погашение черновиков + свежий снимок. С 036/П.1 409
   *  несёт fresh_operands ОДНОЙ оси (слепок): после её применения повторный
   *  POST уходит по свежему слепку и прежнему родителю — второго 409 нет. */
  const writeOnce = useCallback(
    async (args: {
      snapshot: ReleasePlanSnapshot;
      savedManual: ManualInputs;
      parentBatchId: number | null;
      planIdentity: string | null;
    }) => {
      // 030/П.4: основание опционально — безымянных черновиков не блокируем
      // (external_ref "" контрактно валидна, серверного минимума нет).
      setSaveError(null);
      setSaveFlow("saving");
      let outcome: SaveOutcome;
      let versionAccepted: PlanVersionAccepted | null = null;
      try {
        const batch = buildDeclaredBatch({
          drafts,
          snapshot: args.snapshot,
          savedManual: args.savedManual,
          directionCodeOf: vitrineDirectionCode,
          basisById,
          // 034/П.6: ключ ДЕТЕРМИНИРОВАН от операндов и строк пачки; refNonce —
          // конфликт-разворот («Начать новую пачку»).
          clientRef: null,
          refNonce,
          parentBatchId: args.parentBatchId ?? 0,
        });
        if (!batch.ok) {
          outcome = { kind: "rejected", message: batch.error };
        } else {
          const accepted = await postDeclaredLoad(batch.payload);
          outcome = { kind: "accepted", accepted };
          // Версия — от операндов ПОДТВЕРЖДЕНИЯ (снимок до перечитывания) +
          // новая пачка в наборе входов (воспроизведение = операнды
          // подтверждения + пачка — накопление корректировок, 035/П.4).
          // Провал версии входы не откатывает (две записи — не одна
          // транзакция): исход ниже решает, что показывать.
          const version = buildPlanVersionPayload({
            snapshot: args.snapshot,
            acceptedBatchId: accepted.batch_id,
            locks,
            ostAssign: months[ostCut] ?? null,
            // 034/П.6: тот же детерминированный ключ, что у пачки — одна
            // отправка, один client_ref.
            clientRef: batch.payload.client_ref,
            // 034/П.2: родитель записи — «Версия» (основа stale-409), не эталон.
            parentBatchId: args.parentBatchId,
            // 028/П.5: в режиме корректировки — новая версия ТОГО ЖЕ плана.
            planIdentity: args.planIdentity,
          });
          if (!version.ok) {
            outcome = { kind: "rejected", message: version.error };
          } else {
            versionAccepted = await postPlanVersion(version.payload);
          }
        }
      } catch (e) {
        if (e instanceof DeclaredConflictError && e.code === "stale_basis") {
          setStaleFresh((e.freshOperands as FreshOperands | undefined) ?? null);
          outcome = { kind: "stale", message: e.message };
        } else if (e instanceof DeclaredConflictError && e.code === "client_ref_conflict") {
          outcome = { kind: "conflict", message: e.message };
        } else {
          outcome = {
            kind: "rejected",
            message: e instanceof Error ? e.message : String(e),
          };
        }
      }
      const plan = mapSaveOutcome(outcome);
      setSaveFlow(plan.flow);
      setSaveMsg(
        plan.banner && versionAccepted
          ? `${plan.banner} ${versionBanner(versionAccepted)}`
          : plan.banner,
      );
      if (plan.flow === "saved") {
        // успех: черновики погашены (сток очищается), витрина — со свежего снимка
        setSaveOpen(false);
        setStaleFresh(null);
        setBasisById({});
        setDrafts(EMPTY_DRAFTS);
        // 034/П.1: записанная версия — новая «последняя сохранённая» под
        // эталоном: «Версия» возвращается к дефолту (не держится на прежнем
        // ручном выборе), parentForWrite подхватит её со свежего снимка.
        setUserPickedVersion(false);
        setVersionId(null);
        setReloadTick((t) => t + 1);
        return;
      }
      if (plan.flow === "stale") {
        setSaveOpen(false);
        setStaleOpen(true); // диалог со свежими операндами + «Обновить Версию и переподтвердить»
        return;
      }
      if (plan.flow === "conflict") {
        setSaveOpen(false);
        setConflictOpen(true); // «Начать новую пачку»
        return;
      }
      // 422/сеть: модаль жива с {detail}, черновики живы — повтор кнопкой
      // пересоберёт ту же пачку (тот же client_ref — идемпотентный повтор)
      setSaveError(plan.modalError);
    },
    [drafts, basisById, refNonce, locks, months, ostCut],
  );

  /** «Записать» (035/П.5: ОДНО действие — пачка входов И версия): операнды
   *  действующего снимка, родитель — «Версия» (parentForWrite), identity —
   *  режим записи (modeInfo). Предпросмотр модали (мемо built) собран из тех
   *  же входов — чистая функция, записи совпадают. */
  const submitSave = async () => {
    if (!model || !snapshot) return;
    await writeOnce({
      snapshot,
      savedManual: model.savedManual,
      parentBatchId: parentForWrite,
      planIdentity: modeInfo.identity,
    });
  };

  /** 409 stale → 036/П.1 (REQ-2): «Обновить слепок и переподтвердить» —
   *  применить fresh_operands (ТОЛЬКО слепок; «Версия» (родитель записи) и
   *  «Базис» (эталон) НЕ трогаются — выбор версии явный, «свежего поверх
   *  выбора» не существует, живой кейс №27; Базис — руками и навсегда,
   *  дефект 15.12) И ДОИСПОЛНИТЬ запись автоматом: снимок перечитывается от
   *  свежего слепка, пачка и версия пишутся от него — без повторного ручного
   *  «Записать». Максимум ОДИН авто-цикл (staleCycles): повторный 409 — живая
   *  гонка (кто-то записал между POST'ами) — оставляет ручное подтверждение.
   *  Повторный POST уходит по свежему слепку и прежнему родителю (409 с 036
   *  несёт одну ось). Черновики живы: пачка та же, 409 ничего не записал —
   *  повтора с другим телом нет. */
  const handleStaleConfirm = useCallback(async () => {
    // 036/П.1: применяем ТОЛЬКО слепок — sel.versionId === effectiveVersionId
    // всегда; версия/базис записи не подменяются.
    const sel = applyFreshOperands({ versionId: effectiveVersionId, captureId }, staleFresh);
    setCaptureId(sel.captureId);
    setStaleOpen(false);
    setSaveFlow("idle");
    setSaveMsg(null);
    const auto = staleCycles === 0; // максимум один АВТО-цикл (035/П.5)
    setStaleCycles((c) => c + 1);
    if (!auto) {
      // живая гонка: операнды применены, подтверждение открывается заново —
      // запись доведёт пользователь кнопкой «Записать» от свежего снимка
      setReloadTick((t) => t + 1);
      setSaveOpen(true);
      return;
    }
    setSaveOpen(true); // модаль жива, спиннер «Записать» = запись идёт
    try {
      // свежий снимок от ПРИМЕНЁННЫХ операндов — ДО рендера: хвост записи
      // собирает пачку синхронно от него, а не от устаревшего мемо
      const data = await fetchSnapshot({
        start: start ?? defaultWindowStart(),
        horizon,
        basis_batch_id: basisId ?? undefined,
        capture_id: sel.captureId ?? undefined,
        // селект «Версии» — ПРЕЖНИЙ выбор (ось версии из 409 не приходит):
        // versionScopeParams(true, …) — входы выбранной версии/чистый лист
        ...versionScopeParams(true, sel.versionId),
      });
      setSnapshot(data);
      const model2 = buildScreenModel(data);
      // родитель/identity — как у штатной записи, но от СВЕЖЕГО снимка:
      // выбранная версия (родитель записи — НЕ операнд 409 с 036), её
      // identity (запись цепочки); версии нет в выдаче (черновик под чужим
      // базисом) — «— новая», identity NULL: новый план (осознанная грань,
      // см. заморозку 035)
      const entry =
        data.basis.versions_under.find((v) => v.load_batch_id === sel.versionId) ??
        data.basis.versions.find((v) => v.load_batch_id === sel.versionId) ??
        null;
      const parent =
        sel.versionId ??
        data.basis.versions_under[0]?.load_batch_id ??
        data.basis.versions[0]?.load_batch_id ??
        null;
      await writeOnce({
        snapshot: data,
        savedManual: model2.savedManual,
        parentBatchId: parent,
        planIdentity: entry?.plan_identity ?? null,
      });
    } catch (e) {
      // перечитка не удалась: ручной путь — операнды применены, модаль жива
      setSaveFlow("idle");
      setSaveError(e instanceof Error ? e.message : String(e));
    }
  }, [
    effectiveVersionId,
    captureId,
    staleFresh,
    staleCycles,
    start,
    horizon,
    basisId,
    writeOnce,
  ]);

  /** 409 conflict: новая пачка — новый client_ref, подтверждение заново
   *  (черновики живы; ступеней больше нет — 035/П.5). */
  const handleConflictRestart = useCallback(() => {
    // 034/П.6: детерминированный ключ у той же пачки — тот же; конфликт-разворот
    // суффиксует nonce (НОВЫЙ ключ той же пачки).
    setConflictOpen(false);
    setSaveFlow("idle");
    setSaveMsg(null);
    setRefNonce((n) => n + 1);
    setSaveError(null);
    setSaveOpen(true);
  }, []);

  /** П.4 (REQ-4, В12): «Шаблон с базисом» — оперативный шаблон с capture_id текущего
   *  слепка: сервер пишет метку «Батч-основа: N» и читает её обратно при загрузке —
   *  так базис создаётся с экрана, без ручных URL. Показатель — «План выпуска»
   *  (оперативный вид объявлен только для него, FR-020). */
  const handleDownloadBasisTemplate = async () => {
    if (!snapshot?.snapshot) return;
    try {
      await downloadPlanTemplate("Оперативный", "План выпуска", snapshot.snapshot.capture_id);
    } catch (e) {
      notifications.show({
        message: `Шаблон не скачался: ${e instanceof Error ? e.message : String(e)}`,
        color: "red",
        autoClose: 5000,
      });
    }
  };

  /** 028/П.6 (REQ-6, чек-лист 36) → 034: «Согласовать» действует на выбранную
   *  «ВЕРСИЮ» — переводит живой черновик в согласованный (после еженедельного
   *  совещания). Сервер — POST /planning/versions/{id}/approve (идемпотентен,
   *  вычищенная — 422); строки версии не меняются. После согласования снимок
   *  перечитывается: статус виден точкой в селекте «Версии» (и в списке
   *  «Базиса»), дефолт эталона — последний согласованный (автовыбор выше —
   *  если пользователь не трогал селект «Базиса»). */
  const handleApprove = useCallback(async () => {
    if (selVersion?.plan_version_id == null) return;
    setApproving(true);
    try {
      const approved = await postPlanVersionApprove(selVersion.plan_version_id);
      notifications.show({
        message: `План №${approved.version_id} согласован — статус обновится в селекте «Версии»`,
        color: "gray",
        autoClose: 3000,
      });
      setReloadTick((t) => t + 1);
    } catch (e) {
      notifications.show({
        message: `Согласование не удалось: ${e instanceof Error ? e.message : String(e)}`,
        color: "red",
        autoClose: 5000,
      });
    } finally {
      setApproving(false);
    }
  }, [selVersion]);

  /** «⤓ Excel» (П.3 часть 5, REQ-6): книга собирается на клиенте из СОСТОЯНИЯ
   *  экрана — «что видно — то и выгружается» (месяцы, замки, фильтры строк);
   *  серверного эндпоинта нет — файл операторский артефакт, не контрактный обмен. */
  const handleExport = async () => {
    if (!model || !vitrine) return;
    try {
      await exportPlanExcel({
        model,
        vitrine,
        drafts,
        selected,
        locks,
        ostAssign: ostCut,
        filters,
        showRelease,
        basisLabel,
        now: new Date(),
      });
    } catch (e) {
      notifications.show({
        message: `Выгрузка Excel не удалась: ${e instanceof Error ? e.message : String(e)}`,
        color: "red",
        autoClose: 5000,
      });
    }
  };

  const resetDrafts = () => {
    setDrafts(EMPTY_DRAFTS);
    setBasisById({});
    setEditing(null);
    setResetOpen(false);
    toast("Черновики сброшены");
  };

  // ── данные диалогов ──

  const corrFormData = useMemo(() => {
    if (!corrForm || !model || !effManual || !vitrine) return null;
    const month = months[corrForm.mi];
    const cur = correctionValue(effManual, corrForm.direction, corrForm.group, month);
    const rc = vitrine.rowCalc.get(`${corrForm.direction}|${corrForm.group}`)?.[corrForm.mi];
    return {
      meta: {
        direction: corrForm.direction,
        directionCode: vitrineDirectionCode(corrForm.direction),
        group: corrForm.group,
        groupName: model.groupName.get(corrForm.group) ?? corrForm.group,
        monthKey: month,
        monthLabel: monthMeta(month).label,
        monthOpen: locks[corrForm.mi],
      },
      current: { value: cur?.value ?? null, basis: cur?.basis ?? "" },
      preview: { ez: rc?.ez ?? 0, pn: rc?.pn ?? 0 },
    };
  }, [corrForm, model, effManual, vitrine, months, locks]);

  const trfEdData = useMemo(() => {
    if (!trfEd || !model || !vitrine) return null;
    const from = months[trfEd.mi];
    const to = addMonths(from, 1);
    const out = drafts.transfers.find((t) => t.group === trfEd.group && t.from === from);
    return {
      meta: {
        group: trfEd.group,
        groupName: model.groupName.get(trfEd.group) ?? trfEd.group,
        from,
        fromShort: monthMeta(from).short,
        to,
        toShort: monthMeta(to).short,
        toOutsideWindow: !months.includes(to),
        ost: vitrine.groups.get(trfEd.group)?.[trfEd.mi]?.ost ?? null,
      },
      prefill: out && out.base != null && out.delta != null ? { base: out.base, delta: out.delta } : null,
    };
  }, [trfEd, model, vitrine, months, drafts]);

  const trfFormData = useMemo(() => {
    if (!trfForm || !trfFormFrom || !model || !savedWithBasis) return null;
    const fromSel = trfFormFrom;
    const active = (t: { group: string; from: string; to: string }): boolean =>
      !drafts.cancels.some(
        (c) => c.group === t.group && c.from === t.from && c.to === t.to,
      ) &&
      !drafts.transfers.some(
        (dt) => dt.group === t.group && dt.from === t.from && dt.to === t.to,
      );
    const savedList: TrfListItem[] = savedWithBasis.transfers
      .filter((t) => t.group === trfForm.group && (t.from === fromSel || t.to === fromSel))
      .filter(active)
      .map((t) => ({
        key: `sv|${t.group}|${t.from}|${t.to}`,
        from: t.from,
        to: t.to,
        mass: t.mass,
        comp: t.comp,
        basis: t.basis,
        isDraft: false,
      }));
    const draftList: TrfListItem[] = drafts.transfers
      .filter((t) => t.group === trfForm.group && (t.from === fromSel || t.to === fromSel))
      .map((t) => ({
        key: t.id,
        from: t.from,
        to: t.to,
        mass: t.mass,
        comp: t.comp,
        basis: t.basis,
        isDraft: true,
      }));
    return {
      group: trfForm.group,
      groupName: model.groupName.get(trfForm.group) ?? trfForm.group,
      list: [...draftList, ...savedList],
      pendingCancels: drafts.cancels
        .filter((c) => c.group === trfForm.group)
        .map((c) => ({ from: c.from, to: c.to })),
    };
  }, [trfForm, trfFormFrom, model, savedWithBasis, drafts]);

  const header = (
    <div className="fp-pghead">
      <h1>План выпуска</h1>
      <Group gap="xs" wrap="wrap">
        {snapshot?.snapshot ? (
          <span className="fp-chip ok" data-tip="Момент фиксации слепка">
            <span className="dot" />
            слепок #{snapshot.snapshot.capture_id} от {dateShort(snapshot.snapshot.as_of)} {snapshot.snapshot.as_of.slice(11, 16)}
          </span>
        ) : (
          !loading && <span className="fp-chip">слепок: —</span>
        )}
        {snapshot?.basis.selected && (
          <span
            className="fp-chip"
            data-tip="Базис — эталон сравнения (прошлый план)"
          >
            базис: {basisLabel}
          </span>
        )}
      </Group>
    </div>
  );

  if (loading && !snapshot) {
    return (
      <div className="fp-screen">
        <Stack gap="sm">
          {header}
          {[0, 1, 2, 3].map((i) => (
            <div className="fp-skel" key={i}>
              <div className="fp-sk" style={{ width: `${60 - i * 8}%` }} />
              <div className="fp-sk" style={{ width: "90%" }} />
              <div className="fp-sk" style={{ width: "78%" }} />
            </div>
          ))}
        </Stack>
      </div>
    );
  }

  if (error && !snapshot) {
    return (
      <div className="fp-screen">
        <Stack gap="sm">
          {header}
          <Alert
            color="red"
            icon={<IconAlertCircle size={18} />}
            title="Слепок недоступен"
          >
            <Group gap="sm" justify="space-between" wrap="nowrap">
              <span style={{ flexGrow: 1 }}>
                {error}. Черновики не потеряны — они живут в этом экране.
              </span>
              <Button
                size="xs"
                variant="light"
                leftSection={<IconRefresh size={14} />}
                onClick={() => setReloadTick((t) => t + 1)}
              >
                Повторить
              </Button>
            </Group>
          </Alert>
        </Stack>
      </div>
    );
  }

  if (!snapshot?.snapshot || !model || !vitrine || !effManual) {
    return (
      <div className="fp-screen">
        <Stack gap="sm">
          {header}
          <Paper withBorder p="xl" radius="md" ta="center">
            <Stack gap="sm" align="center">
              <Text fw={600}>Слепок не сформирован</Text>
              <Text size="sm" c="dimmed" maw={520}>
                Нет ни одного принятого слепка регистра захвата для окна планирования.
                Проверь загрузку выгрузок ФП (раздел «Загрузка плана»).
              </Text>
              <Button variant="light" leftSection={<IconRefresh size={14} />} onClick={() => setReloadTick((t) => t + 1)}>
                Обновить
              </Button>
            </Stack>
          </Paper>
        </Stack>
      </div>
    );
  }

  // Показ селекта — действующая версия из снимка (basisId=null = «последняя»),

  // а не пусто: срез честно отражает то, что отрисовано.
  const effectiveBasisId =
    basisId ??
    (snapshot.basis.selected &&
    basisOptions.some((o) => o.value === String(snapshot.basis.selected!.load_batch_id))
      ? snapshot.basis.selected.load_batch_id
      : null);

  return (
    <div className="fp-screen">
      <Stack gap={0}>
        {header}
        {error && (
          <Alert color="red" icon={<IconAlertCircle size={16} />} mb="sm">
            <Group gap="sm" justify="space-between" wrap="nowrap">
              <span style={{ flexGrow: 1 }}>Не удалось обновить снимок: {error}. Показан предыдущий.</span>
              <Button size="xs" variant="light" onClick={() => setReloadTick((t) => t + 1)}>
                Повторить
              </Button>
            </Group>
          </Alert>
        )}
        <SaveFlowBanner
          flow={saveFlow}
          message={saveMsg}
          onRefresh={handleStaleConfirm}
          onNewBatch={handleConflictRestart}
          onDismiss={() => {
            setSaveFlow("idle");
            setSaveMsg(null);
          }}
        />
        <PlanToolbar
          tab={tab}
          onTabChange={setTab}
          start={start}
          onStartChange={setStart}
          horizon={horizon}
          onHorizonChange={setHorizon}
          basisId={effectiveBasisId}
          basisOptions={basisOptions}
          onBasisChange={handleBasisChange}
          versionValue={versionValue}
          versionOptions={versionOptions}
          onVersionChange={handleVersionChange}
          versionFresh={versionFresh}
          unsavedFormation={unsavedFormation}
          onJumpToFormation={handleJumpToFormation}
          captures={captureOptions}
          captureId={snapshot?.snapshot?.capture_id ?? null}
          onCaptureChange={setCaptureId}
          modeText={modeInfo.text}
          modeIsCorrection={modeInfo.isCorrection}
          canApprove={canApproveDraft(selVersion)}
          approving={approving}
          onApprove={() => setApproveOpen(true)}
          months={months}
          selected={selected}
          onToggleMonth={toggleMonth}
          locks={locks}
          onToggleLock={toggleLock}
          draftCount={draftsN}
          onResetDrafts={() => setResetOpen(true)}
          onSave={handleSave}
          onExport={() => void handleExport()}
          onDownloadBasisTemplate={() => void handleDownloadBasisTemplate()}
          canEdit
          saving={saveFlow === "saving"}
        />
        {loading && (
          <Group gap="sm" mb="sm">
            <Loader size="xs" />
            <Text size="sm" c="dimmed">
              Обновляю снимок операндов…
            </Text>
          </Group>
        )}
        <div aria-live="polite">
          {tab === "plan" ? (
            <>
              <OrdersTable
                model={model}
                vitrine={vitrine}
                selected={selected}
                locks={locks}
                filters={filters}
                onFiltersChange={setFilters}
                showRelease={showRelease}
                onShowReleaseChange={setShowRelease}
                basisLabel={basisLabel}
                snapshotId={snapshot.snapshot.capture_id}
                todayShort={todayShort}
                input={{
                  drafts,
                  editing,
                  onCorrEdit: (key) => setEditing({ kind: "corr", ...key }),
                  onCorrCommit: commitCorr,
                  onInlineCancel: () => setEditing(null),
                  onCorrForm: openCorrForm,
                  onCorrRevert: revertCorr,
                  onReorder: commitReorder,
                }}
              />
              <OutputTable
                model={model}
                vitrine={vitrine}
                selected={selected}
                locks={locks}
                ostCut={ostCut}
                onOstCutChange={setOstCutOverride}
                basisLabel={basisLabel}
                input={{
                  drafts,
                  editing,
                  onTrfEdit: (key) => setEditing({ kind: "trf", ...key }),
                  onTrfCommit: commitTrf,
                  onInlineCancel: () => setEditing(null),
                  onTrfEditor: openTrfEditor,
                  onTrfRevert: revertTrf,
                }}
              />
              <BalancePanel vitrine={vitrine} />
            </>
          ) : (
            <CmpTable
              model={model}
              vitrine={vitrine}
              selected={selected}
              manual={effManual}
              basisAsOfShort={basisAsOfShort}
            />
          )}
        </div>
      </Stack>

      {built && (
        <SaveModal
          opened={saveOpen}
          onClose={() => setSaveOpen(false)}
          rows={built.ok ? built.rows : []}
          blockReason={built.ok ? null : built.error}
          balances={{
            before: vitrineSaved?.bal ?? [],
            after: vitrine?.bal ?? [],
          }}
          captureId={snapshot.snapshot.capture_id}
          basisLabel={basisLabel}
          parentLabel={parentLabel}
          groupNameOf={(code) => model.groupName.get(code) ?? code}
          basisById={basisById}
          onBasisChange={(draftId, value) =>
            setBasisById((m) => ({ ...m, [draftId]: value }))
          }
          error={saveError}
          saving={saveFlow === "saving"}
          onSubmit={() => void submitSave()}
        />
      )}

      <StaleDialog
        opened={staleOpen}
        onClose={() => setStaleOpen(false)}
        onConfirm={handleStaleConfirm}
        message={saveMsg ?? "Версия записи устарела."}
        fresh={staleFresh}
        current={{ captureId: snapshot.snapshot.capture_id }}
      />

      <ConflictDialog
        opened={conflictOpen}
        onClose={() => setConflictOpen(false)}
        onConfirm={handleConflictRestart}
        message={saveMsg ?? "Пачка с этим client_ref уже записана другим составом."}
      />

      {corrFormData && corrForm && (
        <CorrectionFormModal
          opened
          onClose={() => setCorrForm(null)}
          meta={corrFormData.meta}
          current={corrFormData.current}
          preview={corrFormData.preview}
          onSubmit={(v, basis) => submitCorrForm(corrForm, v, basis)}
        />
      )}

      {trfEdData && trfEd && (
        <TransferEditorModal
          opened
          onClose={() => setTrfEd(null)}
          onOpenList={() => openTrfForm(trfEd)}
          meta={trfEdData.meta}
          prefill={trfEdData.prefill}
          onSubmit={(base, delta) => submitTrfEditor(trfEd, base, delta)}
        />
      )}

      {trfFormData && trfForm && trfFormFrom && (
        <TransferListModal
          opened
          onClose={() => setTrfForm(null)}
          meta={{
            group: trfFormData.group,
            groupName: trfFormData.groupName,
            months: months.map((m) => ({ key: m, label: monthMeta(m).label, short: monthMeta(m).short })),
          }}
          currentFrom={trfFormFrom}
          list={trfFormData.list}
          pendingCancels={trfFormData.pendingCancels}
          onSubmit={(from, mass, basis) => submitTrfList(trfForm.group, from, mass, basis)}
          onFromChange={setTrfFormFrom}
          onRemoveDraft={(id) => {
            setDrafts((d) => removeTransferDraft(d, id));
            toast("Черновик переноса убран");
          }}
          onRevertSaved={(from, to) => {
            setDrafts((d) => cancelSavedTransfer(d, trfForm.group, from, to));
            toast("Черновик отката переноса (FR-031: новая правка)");
          }}
          onUncancel={(from, to) => {
            setDrafts((d) => removeCancelDraft(d, trfForm.group, from, to));
            toast("Откат отменён — перенос возвращён");
          }}
        />
      )}

      <Modal
        opened={resetOpen}
        onClose={() => setResetOpen(false)}
        title="Сбросить черновики?"
        trapFocus
        closeOnEscape
        returnFocus
        size={440}
      >
        <Stack gap="sm">
          <Text size="sm">
            Будет сброшено черновиков: <b>{draftsN}</b>. Витрина вернётся к сохранённым входам
            (снимок + declared). Действие нельзя отменить.
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setResetOpen(false)}>
              Отменить
            </Button>
            <Button color="red" onClick={resetDrafts}>
              Сбросить
            </Button>
          </Group>
        </Stack>
      </Modal>

      {/* 033/П.7 (REQ-7г): «Согласовать» — confirm-диалог ДО действия (образец —
          reset-модал выше / SaveDialogs): статус → согласованный, версия
          станет эталоном; строки плана не меняются. */}
      <Modal
        opened={approveOpen}
        onClose={() => setApproveOpen(false)}
        title="Согласовать черновик?"
        trapFocus
        closeOnEscape
        returnFocus
        size={440}
      >
        <Stack gap="sm">
          <Text size="sm">Статус → согласованный, версия станет эталоном.</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setApproveOpen(false)}>
              Отмена
            </Button>
            <Button
              onClick={() => {
                setApproveOpen(false);
                void handleApprove();
              }}
            >
              Согласовать
            </Button>
          </Group>
        </Stack>
      </Modal>
    </div>
  );
}
