// API-клиент fin-plan. Базовый префикс — /api/v1/fin-plan
// (Vite проксирует /api → :8080 в режиме разработки).

// `import type` стирается при сборке — не тянет planColumns.ts (и его логику) в бандл api.ts,
// только определения типов. Единственный источник формы этих двух объектов — planColumns.ts
// (найдено /speckit-review, N4: было продублировано, разошлось бы молча при правке одной стороны).
import type { IndicatorMeasureDictItem, MeasureDictItem } from "./planColumns";

const TOKEN_KEY = "fin_plan_jwt";
const API = "/api/v1/fin-plan";

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? "";
}
export function saveToken(t: string): void {
  localStorage.setItem(TOKEN_KEY, t);
}
export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

function authHeaders(json: boolean): Record<string, string> {
  const h: Record<string, string> = {};
  const t = getToken();
  if (t) h["Authorization"] = `Bearer ${t}`;
  if (json) h["Content-Type"] = "application/json";
  return h;
}

/** Разбор ответа: 401 → чистим токен и уводим на логин. */
async function handleResponse<T>(r: Response): Promise<T> {
  if (r.status === 401) {
    clearToken();
    window.location.href = "/login";
    throw new Error("Требуется вход");
  }
  if (!r.ok) throw new Error(await errorText(r));
  if (r.status === 204) return undefined as T; // DELETE — тела нет
  return (await r.json()) as T;
}

/** Вытащить человекочитаемое сообщение из ответа FastAPI ({"detail": "..."}). */
async function errorText(r: Response): Promise<string> {
  try {
    const data = await r.json();
    const detail = (data as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (detail) return JSON.stringify(detail);
  } catch {
    /* тело не JSON — покажем статус */
  }
  return `Ошибка ${r.status}`;
}

export async function apiGet<T>(path: string): Promise<T> {
  return handleResponse<T>(await fetch(path, { headers: authHeaders(false) }));
}

/** POST multipart/form-data. Content-Type НЕ выставляем — браузер сам проставит boundary. */
export async function apiPostMultipart<T>(path: string, body: FormData): Promise<T> {
  return handleResponse<T>(
    await fetch(path, { method: "POST", headers: authHeaders(false), body }),
  );
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  return handleResponse<T>(
    await fetch(path, {
      method: "POST",
      headers: authHeaders(true),
      body: JSON.stringify(body),
    }),
  );
}

export async function apiPut<T>(path: string, body: unknown): Promise<T> {
  return handleResponse<T>(
    await fetch(path, {
      method: "PUT",
      headers: authHeaders(true),
      body: JSON.stringify(body),
    }),
  );
}

export async function apiDelete(path: string): Promise<void> {
  await handleResponse<void>(
    await fetch(path, { method: "DELETE", headers: authHeaders(false) }),
  );
}

// ─── Авторизация ──────────────────────────────────────────────────────────────

/** Логин через прокси сервиса → identity-сервис retail_users. */
export async function login(email: string, password: string): Promise<void> {
  const r = await fetch(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!r.ok) throw new Error(await errorText(r));
  const data = (await r.json()) as { access_token: string };
  if (!data.access_token) throw new Error("Сервис авторизации не вернул токен");
  saveToken(data.access_token);
}

/** Выход: уведомляем сервис (для аудита) и обязательно чистим токен локально. */
export async function logout(): Promise<void> {
  try {
    await fetch(`${API}/auth/logout`, {
      method: "POST",
      headers: authHeaders(false),
    });
  } catch {
    // Сеть недоступна — выход всё равно должен состояться локально.
  }
  clearToken();
  window.location.href = "/login";
}

/** Email текущего пользователя из payload JWT — только для отображения. */
export function getEmailFromToken(): string {
  try {
    const parts = getToken().split(".");
    if (parts.length !== 3) return "";
    const json = decodeURIComponent(
      atob(parts[1].replace(/-/g, "+").replace(/_/g, "/"))
        .split("")
        .map((c) => "%" + c.charCodeAt(0).toString(16).padStart(2, "0"))
        .join(""),
    );
    return (JSON.parse(json) as { email?: string }).email ?? "";
  } catch {
    return "";
  }
}

// ─── Справочники ──────────────────────────────────────────────────────────────

export interface DictFieldOption {
  value: string;
  label: string;
}

export interface DictField {
  key: string;
  label_ru: string;
  type: "text" | "number" | "boolean" | "select";
  required: boolean;
  help: string;
  options: DictFieldOption[];
}

export interface DictMeta {
  name: string;
  title_ru: string;
  help: string;
  fields: DictField[];
}

export type DictRow = Record<string, unknown> & { id: number };

export interface DictPage {
  name: string;
  title_ru: string;
  total: number;
  limit: number;
  offset: number;
  items: DictRow[];
}

export async function getDictMeta(): Promise<DictMeta[]> {
  const r = await apiGet<{ dictionaries: DictMeta[] }>(`${API}/dictionaries/meta`);
  return r.dictionaries;
}

export async function listDict(
  name: string,
  opts: { q?: string; limit?: number; offset?: number } = {},
): Promise<DictPage> {
  const p = new URLSearchParams();
  if (opts.q) p.set("q", opts.q);
  if (opts.limit != null) p.set("limit", String(opts.limit));
  if (opts.offset != null) p.set("offset", String(opts.offset));
  const qs = p.toString();
  return apiGet<DictPage>(`${API}/dictionaries/${name}${qs ? `?${qs}` : ""}`);
}

export async function createDictItem(
  name: string,
  payload: Record<string, unknown>,
): Promise<DictRow> {
  return apiPost<DictRow>(`${API}/dictionaries/${name}`, payload);
}

export async function updateDictItem(
  name: string,
  id: number,
  payload: Record<string, unknown>,
): Promise<DictRow> {
  return apiPut<DictRow>(`${API}/dictionaries/${name}/${id}`, payload);
}

export async function deleteDictItem(name: string, id: number): Promise<void> {
  await apiDelete(`${API}/dictionaries/${name}/${id}`);
}

// ─── План выпуска: загрузка и сверка ───────────────────────────────────────────

export interface PlanDictItem {
  code: string;
  name: string;
  is_active: boolean;
}

export interface PlanDictionaries {
  plan_kind: PlanDictItem[];
  direction: PlanDictItem[];
  indicator: PlanDictItem[];
  analytic_group: PlanDictItem[];
  contract_type: PlanDictItem[];
  measure: MeasureDictItem[];
  indicator_measure: IndicatorMeasureDictItem[];
}

export interface PlanLoadResult {
  load_batch_id: number;
  row_count: number;
  as_of: string | null;
  param_year: number;
  param_plan_kind: string;
  loaded_at: string;
  loaded_by: string;
  source_file: string;
  indicator: string;
  skipped_preamble: string[];
  negative_margin_rows: number;
}

export interface RowDiscrepancy {
  kind: "missing_in_registry" | "value_mismatch";
  sheet: string;
  row: number;
  column: string;
  period: string;
  direction_code: string;
  analytic_group_code: string;
  expected: string | null;
  actual: string | null;
  delta: string | null;
  measure_code: string;
}

export interface AggregateCheck {
  label: string;
  sheet: string;
  row: number;
  column: string;
  scope: { period: string | null; direction_code: string | null; analytic_group_code: string | null };
  expected: string;
  actual: string;
  delta: string;
  tolerance: string;
  within_tolerance: boolean;
}

export interface ReconcileReport {
  load_batch_id: number;
  param_year: number;
  param_plan_kind: string;
  status: "match" | "discrepancies_found";
  row_count: { source_count: number; load_batch_row_count: number; match: boolean };
  row_discrepancies: RowDiscrepancy[];
  aggregate_checks: AggregateCheck[];
}

/** Плановые справочники для списков формы (F7) — только чтение, не CRUD-реестр. */
export async function getPlanDictionaries(): Promise<PlanDictionaries> {
  return apiGet<PlanDictionaries>(`${API}/plan-output/dictionaries`);
}

export interface LoadPlanOutputParams {
  file: File;
  year: number;
  planKind: string;
  indicator: string;
  asOf?: string;
}

/** Загрузить план новой версией регистра. */
export async function loadPlanOutput(params: LoadPlanOutputParams): Promise<PlanLoadResult> {
  const form = new FormData();
  form.set("file", params.file);
  form.set("year", String(params.year));
  form.set("plan_kind", params.planKind);
  form.set("indicator", params.indicator);
  if (params.asOf) form.set("as_of", params.asOf);
  return apiPostMultipart<PlanLoadResult>(`${API}/plan-output/load`, form);
}

/** Сверить исходный файл с ТЕКУЩЕЙ версией регистра, идентифицированной `loadBatchId`. */
export async function reconcilePlanOutput(
  file: File,
  loadBatchId: number,
): Promise<ReconcileReport> {
  const form = new FormData();
  form.set("file", file);
  form.set("load_batch_id", String(loadBatchId));
  return apiPostMultipart<ReconcileReport>(`${API}/plan-output/reconcile`, form);
}

// ─── План выпуска: просмотр и выгрузка загруженных версий (F7.1) ──────────────

export interface BatchSummary {
  id: number;
  loaded_at: string;
  loaded_by: string;
  source_file: string;
  param_year: number;
  param_plan_kind: string;
  as_of: string | null;
  row_count: number;
  // F10: `null` = строки версии на месте; заполнено = удалены (или удаляются). `row_count` при
  // этом НЕ обнуляется — это объявленное при загрузке число строк, а не счётчик текущих, поэтому
  // «row_count: 3, строки удалены» — не рассинхрон, а два разных факта.
  rows_purged_at: string | null;
  // F9.3/REQ-7: выводится из строк регистра, не хранится; обычно ровно один элемент, но не
  // сворачивается до "первого попавшегося" при рассинхроне (FR-020).
  indicator_codes: string[];
  indicator_names: string[];
}

// F9.3: код одной из мер строки — используется вместо `unknown`-каста там, где колонка меры
// выбрана динамически (`PlansPage.tsx`, найдено /speckit-review, N2). F11.1: +`mass_fine_g`
// (найдено /speckit-verify, Н1 — тип не должен лгать о доступных полях после правки бэкенда).
export type MeasureCode = "mass_g" | "revenue" | "margin" | "turnover_months" | "mass_fine_g";

export interface PlanRow {
  load_batch_id: number;
  loaded_at: string;
  period: string;
  indicator_code: string;
  indicator_name: string;
  plan_kind_code: string;
  direction_code: string;
  analytic_group_code: string;
  analytic_group_name: string;
  contract_type_code: string;
  // F9.3: `mass_g` и раньше мог быть `null` для показателей без массы (тип был неточным до этой
  // задачи, не новой регрессией) — исправлено вместе с добавлением трёх новых мер.
  mass_g: string | null;
  revenue: string | null;
  margin: string | null;
  turnover_months: string | null;
  // F11.1: пятая мера («Масса в чистоте, г») — заполнена только у «Плана выпуска».
  mass_fine_g: string | null;
}

export interface BatchRowsPage {
  total: number;
  limit: number;
  offset: number;
  // F10: версии из запроса, строки которых не отданы, потому что удалены (или удаляются). Ни в
  // `items`, ни в `total` их строк нет — и это НАЗЫВАЕТСЯ явно, иначе «версия очищена» было бы
  // неотличимо от «версия пустая». Отказа при этом нет: одна очищенная версия не должна ломать
  // просмотр остальных из той же выборки.
  purged_batch_ids: number[];
  items: PlanRow[];
}

/** Фильтры просмотра (F7.2) — не заданы = без ограничения (все виды плана / все показатели). */
export interface BatchFilters {
  planKind?: string;
  indicatorCode?: string;
}

function appendBatchFilters(p: URLSearchParams, filters: BatchFilters): void {
  if (filters.planKind) p.set("plan_kind", filters.planKind);
  if (filters.indicatorCode) p.set("indicator_code", filters.indicatorCode);
}

/** N последних версий, ПОДХОДЯЩИХ под фильтр, по `loaded_at DESC` — резолв в закреплённые `id`. */
export async function getLoadBatches(
  limit: 1 | 2 | 3,
  filters: BatchFilters = {},
): Promise<BatchSummary[]> {
  const p = new URLSearchParams({ limit: String(limit) });
  appendBatchFilters(p, filters);
  const r = await apiGet<{ batches: BatchSummary[] }>(
    `${API}/plan-output/batches?${p.toString()}`,
  );
  return r.batches;
}

/** Плоские строки закреплённых версий, постранично. `batchIds` — из `getLoadBatches`, НЕ пересчитывать. */
export async function getBatchRows(
  batchIds: number[],
  limit: number,
  offset: number,
  filters: BatchFilters = {},
): Promise<BatchRowsPage> {
  const p = new URLSearchParams({
    batch_ids: batchIds.join(","),
    limit: String(limit),
    offset: String(offset),
  });
  appendBatchFilters(p, filters);
  return apiGet<BatchRowsPage>(`${API}/plan-output/batches/rows?${p.toString()}`);
}

/**
 * Скачать файл по `fetch` + `Blob` (не `<a href>` — простая ссылка не понесёт `Authorization` и
 * получит 401). Общий хвост для `downloadBatchesExport`/`downloadPlanTemplate`.
 */
async function fetchAndDownload(url: string, fallbackFilename: string): Promise<void> {
  const r = await fetch(url, { headers: authHeaders(false) });
  if (r.status === 401) {
    clearToken();
    window.location.href = "/login";
    throw new Error("Требуется вход");
  }
  if (!r.ok) throw new Error(await errorText(r));

  const blob = await r.blob();
  const disposition = r.headers.get("Content-Disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  const filename = match?.[1] ?? fallbackFilename;

  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(objectUrl);
}

/** Скачать ПОЛНЫЙ набор строк закреплённых версий файлом — с теми же фильтрами, что на экране. */
export async function downloadBatchesExport(
  batchIds: number[],
  filters: BatchFilters = {},
): Promise<void> {
  const p = new URLSearchParams({ batch_ids: batchIds.join(",") });
  appendBatchFilters(p, filters);
  await fetchAndDownload(
    `${API}/plan-output/batches/export?${p.toString()}`,
    "plan-vypuska.xlsx",
  );
}

/** Скачать пустой шаблон загрузки для (вида плана, показателя) — структура из справочников. */
export async function downloadPlanTemplate(
  planKind: string,
  indicator: string,
  captureId?: number | null,
): Promise<void> {
  const p = new URLSearchParams({ plan_kind: planKind, indicator });
  if (captureId != null) p.set("capture_id", String(captureId));
  await fetchAndDownload(`${API}/plan-output/template?${p.toString()}`, "shablon.xlsx");
}

// ─── План выпуска: экран «Планирование» (Э2-1, окно 024) ─────────────────────────

/** Метаданные версии плана (агрегирующий GET отдаёт их в basis.versions/annual_batches). */
export interface PlanBatchInfo {
  load_batch_id: number;
  loaded_at: string;
  param_year: number;
  param_plan_kind: string;
  as_of: string | null;
  source_file: string;
  capture_id: number | null;
}

/** Слепок-основа (последний принятый summary): основа среза и будущей записи (F18). */
export interface SnapshotInfo {
  capture_id: number;
  as_of: string;
  row_count: number;
  grain: string;
}

export interface DirectionRef {
  channel: string;
  name: string;
}

export interface GroupRef {
  code: string;
  name: string;
  metal: string;
}

/** Факт слепка: сумма mass_g по (направление × группа × месяц × вид). */
export interface FactItem {
  direction: string;
  analytic_group_code: string;
  period: string;
  source_code: string;
  mass_g: string;
}

/** Действующая корректировка (period = request_period, оси совпадают). */
export interface DeclaredCorrectionItem {
  /** Батч последней строки ключа (окно 027, П.5): набор входов версии и откаты. */
  batch_id: number;
  direction_code: string;
  analytic_group_code: string;
  period: string;
  mass_g: string;
}

/** Действующий перенос: request_period = X (исходящий), period = X+1 (приходящий). */
export interface DeclaredTransferItem {
  /** Батч последней строки ключа (окно 027, П.5): набор входов версии и откаты. */
  batch_id: number;
  direction_code: string;
  analytic_group_code: string;
  period: string;
  request_period: string;
  mass_g: string;
}

export interface PlanRowItem {
  direction_code: string;
  analytic_group_code: string;
  period: string;
  mass_g: string;
}

/** 033/REQ-2: строка блока `basis_repro` — итоги воспроизведения базиса за
 *  пересечение по одному направлению (код справочника). */
export interface BasisReproItem {
  direction_code: string;
  /** «Расчётный выпуск» базиса (REQ-1, за пересечение), 2 знака. С 038/REQ-2 —
   *  только золото: Σ золотых пар направления. */
  pv: string;
  /** Σ ПланНовый строк базиса за пересечение, 2 знака — только золото. */
  pn: string;
}

/** 038/REQ-1 (П.1): строка разреза ПАР воспроизведения базиса — «направление ×
 *  группа» за пересечение; та же пара, что строка заказов витрины. Золотые пары
 *  в сумме дают `BasisReproItem` направления, серебро — справочно. */
export interface BasisReproPairItem {
  direction_code: string;
  analytic_group_code: string;
  /** «Расчётный выпуск» пары базиса (без переносов), 2 знака. */
  pv: string;
  /** Σ ПланНовый строки пары базиса, 2 знака. */
  pn: string;
}

/** Селект слепка (окно 027, П.5): список последних принятых `summary` со счётчиком
 *  планов, привязанных к слепку (подсветка «по этому слепку уже есть план»). */
export interface CaptureListItem {
  capture_id: number;
  as_of: string;
  row_count: number;
  grain: string;
  plan_count: number;
}

/** Запись селекта базиса (окно 027, П.2): поля экранной записи версии.
 *  Файловые версии заголовка не имеют — поля NULL (селект различает черновики). */
export interface BasisVersionItem extends PlanBatchInfo {
  plan_version_id: number | null;
  plan_status: string | null;
  plan_identity: string | null;
  plan_comment: string | null;
  /** 034/П.2: эталон версии — «версии под базисом» строятся по нему
   *  (null у файловых: заголовка экранной записи нет). */
  basis_batch_id: number | null;
}

/** 032/П.3: несохранённое формирование — пара (базис, слепок) с живыми
 *  входами вне наборов версий («правки между планами»). */
export interface UnsavedFormation {
  basis_batch_id: number;
  capture_id: number;
}

/** Согласованный снимок операндов экрана (GET /planning/release-plan, REQ-2).
 *  Массы — строками: масштаб — часть контракта мер (захват/входы — 3 знака, план — 2). */
export interface ReleasePlanSnapshot {
  snapshot: SnapshotInfo | null;
  captures: CaptureListItem[];
  window: string[];
  basis: {
    selected: PlanBatchInfo | null;
    versions: BasisVersionItem[];
    /** 034/П.2: рабочие версии ПОД выбранным эталоном (basis_batch_id = ему) —
     *  список селекта «Версия» (плюс строка «— новая» на фронте); дефолт —
     *  последняя сохранённая, сюда переключает stale-диалог. */
    versions_under: BasisVersionItem[];
  };
  /** 031/П.2: годовые ПО ГОДАМ окна (переходящее окно несёт оба своих года);
   *  список по году, каждый — последняя версия года с «План выпуска». */
  annual_batches: PlanBatchInfo[];
  directions: DirectionRef[];
  groups: GroupRef[];
  /** 033/REQ-3+REQ-4: справочник «% планового брака» — код группы → ДОЛЯ строкой
   *  в масштабе колонки («0.0500» = 5%), весь справочник (тот же источник, что
   *  load_operands сервера: экран = запись). Отсутствие кода = 0%. */
  scrap_rates: Record<string, string>;
  facts: FactItem[];
  declared_current: DeclaredCorrectionItem[];
  transfers: DeclaredTransferItem[];
  /** 032/П.2+П.3: пары с живыми входами вне наборов версий («правки между
   *  планами») — источник индикатора несохранённого формирования; свежими
   *  первыми. Снимок уже scoped по выбранной паре (фронт сам не фильтрует). */
  unsaved_formations: UnsavedFormation[];
  basis_plan: PlanRowItem[];
  /** 033/REQ-2: итоги ВОСПРОИЗВЕДЕНИЯ базиса за пересечение, по направлениям
   *  (код справочника): pv — «Расчётный выпуск» базиса, pn — Σ ПланНовый строк
   *  базиса. Дельты считает фронт (ПВ_тек − pv, ПН_тек − pn): текущая сторона —
   *  живой расчёт с черновиками, серверу недоступен. null — блока нет
   *  (базиса/пересечения нет либо операнды базиса мертвы). */
  basis_repro: BasisReproItem[] | null;
  /** 038/REQ-1: разрез пар воспроизведения базиса (направление × группа) —
   * pv/pn строк групп в блоке «Выпуск»; сумма золотых пар = basis_repro
   * направления, серебро — справочно. null — вместе с basis_repro. */
  basis_repro_pairs: BasisReproPairItem[] | null;
  annual_plan: PlanRowItem[];
}

export interface ReleasePlanParams {
  start?: string;
  horizon?: number;
  basis_batch_id?: number;
  /** 028/П.3 (REQ-3, чек-лист 33): селект слепка-основы — витрина пересобирается
   *  от выбранного слепка; серверная часть 027 П.5 уже в бою. Нет — последний. */
  capture_id?: number;
  /** 035/П.4: селект «Версия» — запись цепочки под базисом: scoped-выдача входов
   *  от НАБОРА ЕЁ записи (plan_version_input), не от пары. Нет — дефолт сервера
   *  («последняя сохранённая под базисом»). */
  version_batch_id?: number;
  /** 035/П.2: «— новая» (чистый лист) — набор входов версии НЕ воспроизводится. */
  version_is_new?: boolean;
}

/** Снимок операндов на окно: одна сессия чтения, один ответ. */
export async function getReleasePlan(params: ReleasePlanParams = {}): Promise<ReleasePlanSnapshot> {
  const p = new URLSearchParams();
  if (params.start) p.set("start", params.start);
  if (params.horizon != null) p.set("horizon", String(params.horizon));
  if (params.basis_batch_id != null) p.set("basis_batch_id", String(params.basis_batch_id));
  if (params.capture_id != null) p.set("capture_id", String(params.capture_id));
  if (params.version_batch_id != null) p.set("version_batch_id", String(params.version_batch_id));
  if (params.version_is_new != null) p.set("version_is_new", String(params.version_is_new));
  const qs = p.toString();
  return apiGet<ReleasePlanSnapshot>(`${API}/planning/release-plan${qs ? `?${qs}` : ""}`);
}

/** Строка аудита declared-входов (история правок ключа): old NULL = первая правка. */
export interface DeclaredAuditItem {
  batch_id: number;
  period: string;
  request_period: string;
  direction_code: string;
  analytic_group_code: string;
  old_mass_g: string | null;
  new_mass_g: string;
  external_ref: string;
  reverts_batch_id: number | null;
  loaded_at: string;
  loaded_by: string;
}

export interface DeclaredAuditQuery {
  period?: string;
  request_period?: string;
  direction_code?: string;
  analytic_group_code?: string;
  limit?: number;
}

/** История правок полного ключа — для дровера в форме корректировки/переноса. */
export async function getDeclaredAudit(
  query: DeclaredAuditQuery = {},
): Promise<{ items: DeclaredAuditItem[]; total: number; limit: number; offset: number }> {
  const p = new URLSearchParams();
  if (query.period) p.set("period", query.period);
  if (query.request_period) p.set("request_period", query.request_period);
  if (query.direction_code) p.set("direction_code", query.direction_code);
  if (query.analytic_group_code) p.set("analytic_group_code", query.analytic_group_code);
  if (query.limit != null) p.set("limit", String(query.limit));
  const qs = p.toString();
  return apiGet(`${API}/declared-inputs/audit${qs ? `?${qs}` : ""}`);
}

/** Строка пачки записи входов: DeclaredRowIn окна 019 (масса — строкой с 3 знаками). */
export interface DeclaredRowIn {
  period: string;
  request_period: string;
  direction_code: string;
  analytic_group_code: string;
  mass_g: string;
  origin: "manual";
  capture_id: number;
  load_batch_id: number;
  external_ref: string;
}

export interface DeclaredLoadPayload {
  client_ref: string;
  rows: DeclaredRowIn[];
  /** Пачка-откат (окно 027, П.6): батч, чьи записи отменяются нулями; поле 019
   *  одно на пачку — ставится, когда все откаты бьют записи одного батча. */
  reverts_batch_id?: number;
  /** 032/П.1: метка формирования — пара (базис, слепок) контекста экрана в
   *  момент записи. Экран всегда шлёт пару (сборка требует базис и слепок);
   *  сервер допускает и NULL (пачки до 032), полуметку отвергает (422). */
  basis_batch_id?: number;
  capture_id?: number;
}

export interface DeclaredLoadAccepted {
  batch_id: number;
  created: boolean;
  client_ref: string;
  row_count: number;
  status: string;
  loaded_at: string;
  loaded_by: string;
}

/** 409 записи входов: stale_basis (базис сменился) или client_ref_conflict. */
export class DeclaredConflictError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly freshOperands?: unknown,
  ) {
    super(message);
    this.name = "DeclaredConflictError";
  }
}

/**
 * Записать пачку входов (POST /declared-inputs/load). 409 разбирается структурно:
 * apiPost отдаёт текст без кода, а экрану нужны ветки stale_basis / client_ref_conflict.
 * Идемпотентный повтор (тот же client_ref и тело) возвращает существующую версию.
 */
export async function postDeclaredLoad(
  payload: DeclaredLoadPayload,
): Promise<DeclaredLoadAccepted> {
  const r = await fetch(`${API}/declared-inputs/load`, {
    method: "POST",
    headers: authHeaders(true),
    body: JSON.stringify(payload),
  });
  if (r.status === 401) {
    clearToken();
    window.location.href = "/login";
    throw new Error("Требуется вход");
  }
  if (r.status === 409) {
    const data = (await r.json().catch(() => null)) as {
      detail?: { code?: string; detail?: string; fresh_operands?: unknown };
    } | null;
    const detail = data?.detail ?? {};
    throw new DeclaredConflictError(
      typeof detail.detail === "string" ? detail.detail : "Конфликт записи входов",
      detail.code ?? "unknown",
      detail.fresh_operands,
    );
  }
  if (!r.ok) throw new Error(await errorText(r));
  return (await r.json()) as DeclaredLoadAccepted;
}

// ─── План выпуска: запись версии из экрана (Э2-2, окно 027) ──────────────────

/** Тело POST /planning/versions: операнды-ссылки + параметры СРЕЗА записи
 *  (месяцы/замки/отнесение остатков — режим расчёта; итог считает СЕРВЕР,
 *  плановых чисел фронт не присылает). */
export interface PlanVersionIn {
  /** Ключ отправки: идемпотентность повторного «Сохранить» (совпадает с пачкой
   *  входов — одна отправка, один ключ на обе записи). */
  client_ref: string;
  capture_id: number;
  basis_batch_id: number | null;
  /** 034/П.2: родитель записи — версия оси, поверх которой пишем (основа
   *  stale-409); экранные записи несут всегда, null — без защиты оси. */
  parent_batch_id: number | null;
  /** Набор входов версии: батчи, чьи строки — операнды корректировок/переносов. */
  declared_batch_ids: number[];
  months: string[];
  /** true = месяц ОТКРЫТ (канон замков окна 026); длина = months. */
  locks: boolean[];
  ost_assign: string | null;
  /** NULL — новый план (identity сгенерирует сервер); «корректировка» — окно 028. */
  plan_identity: string | null;
  comment: string | null;
}

/** Ответ POST /planning/versions (создано и повтор — одним кодом 200). */
export interface PlanVersionAccepted {
  version_id: number;
  load_batch_id: number;
  created: boolean;
  client_ref: string;
  plan_identity: string;
  status: string;
  row_count: number;
  row_count_orders: number;
  row_count_output: number;
  created_at: string;
  created_by: string;
}

/**
 * Записать версию плана из экрана (POST /planning/versions, П.1). 409 разбирается
 * структурно — коды и форма тела те же, что у записи входов
 * (stale_basis + fresh_operands / client_ref_conflict), поэтому используется тот же
 * DeclaredConflictError: экрану ветки stale/conflict нужны одинаково для обеих
 * записей saveflow. Идемпотентный повтор (тот же client_ref и тело) возвращает
 * существующую версию (created=false).
 */
export async function postPlanVersion(
  payload: PlanVersionIn,
): Promise<PlanVersionAccepted> {
  const r = await fetch(`${API}/planning/versions`, {
    method: "POST",
    headers: authHeaders(true),
    body: JSON.stringify(payload),
  });
  if (r.status === 401) {
    clearToken();
    window.location.href = "/login";
    throw new Error("Требуется вход");
  }
  if (r.status === 409) {
    const data = (await r.json().catch(() => null)) as {
      detail?: { code?: string; detail?: string; fresh_operands?: unknown };
    } | null;
    const detail = data?.detail ?? {};
    throw new DeclaredConflictError(
      typeof detail.detail === "string" ? detail.detail : "Конфликт записи версии плана",
      detail.code ?? "unknown",
      detail.fresh_operands,
    );
  }
  if (!r.ok) throw new Error(await errorText(r));
  return (await r.json()) as PlanVersionAccepted;
}

/** Ответ POST /planning/versions/{id}/approve (028/П.6, REQ-6). */
export interface PlanVersionApproved {
  version_id: number;
  load_batch_id: number;
  status: string;
  approved: boolean;
}

/**
 * Согласовать версию плана — черновик → согласованный (028/П.6, чек-лист 36:
 * еженедельное совещание). Повтор идемпотентен; вычищенная — 422, несуществующая
 * — 404; строки версии не меняются (живой экран приёмки 07.12: без кнопки UI
 * согласование недоступно вовсе).
 */
export async function postPlanVersionApprove(versionId: number): Promise<PlanVersionApproved> {
  const r = await fetch(`${API}/planning/versions/${versionId}/approve`, {
    method: "POST",
    headers: authHeaders(true),
  });
  if (r.status === 401) {
    clearToken();
    window.location.href = "/login";
    throw new Error("Требуется вход");
  }
  if (!r.ok) throw new Error(await errorText(r));
  return (await r.json()) as PlanVersionApproved;
}
