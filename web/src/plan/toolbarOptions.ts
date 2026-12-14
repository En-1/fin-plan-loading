// 028/Э2-1: чистые хелперы тулбара витрины (П.3 селект слепка, П.4 статусы
// базиса, П.6 доступность «Согласовать») — вынесены из Toolbar.tsx (JSX) в
// отдельный модуль ради node --test: состав лейблов и пороги видимости —
// логика экрана, а не рендер (паттерн saveflow.ts из окна 027).
//
// Вход — записи снимка GET /planning/release-plan (api.ts): captures (5
// последних summary с счётчиком планов слепка) и basis.versions (экранные
// записи версий с plan_status/plan_identity). Формат дат — dd.mm от ISO.

/** Опция селекта слепка (П.3): план_count — подсветка «по этому слепку уже
 *  есть план»; серийное поле расширяет ComboboxItem (renderOption читает его). */
export interface CaptureOption {
  value: string;
  label: string;
  capture_id: number;
  plan_count: number;
}

/** Слепок для селекта: поля из CaptureListItem снимка (api.ts). */
export interface CaptureListEntry {
  capture_id: number;
  as_of: string;
  row_count: number;
  plan_count: number;
}

/** «сл.54 · 08.12 · 12 345 стр» — id, дата as_of, число строк (П.3, чек-лист 33). */
export function captureSelectOptions(captures: CaptureListEntry[]): CaptureOption[] {
  return captures.map((c) => {
    const when = `${c.as_of.slice(8, 10)}.${c.as_of.slice(5, 7)}`;
    const rows = String(c.row_count).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return {
      value: String(c.capture_id),
      label: `сл.${c.capture_id} · ${when} · ${rows} стр`,
      capture_id: c.capture_id,
      plan_count: c.plan_count,
    };
  });
}

/** 028/П.3: мягкий индикатор «есть свежее» — показан НЕпоследний слепок.
 *  Не блокер: витрина честно пересобрана от выбранного слепка, списки
 *  упорядочены сервером (свежий — первый). Пустой список — «нет» (нечего
 *  сравнивать), null-выбор — тоже (слепка нет). Достаточно поля capture_id
 *  (работает и на CaptureOption селекта, и на записях снимка). */
export function captureIsStale(captures: { capture_id: number }[], selectedId: number | null): boolean {
  if (selectedId == null || captures.length === 0) return false;
  return selectedId !== captures[0].capture_id;
}

/** 028/Э2-1 (review-волна): статусы экранных версий плана — паритет серверных
 *  литералов STATUS_DRAFT / STATUS_AGREED (screen_version.py: «Сохранить»
 *  пишет черновик, approve — согласование). Фронт дублирует ЗНАЧЕНИЕМ, не
 *  ссылкой — канон HIDDEN_GROUPS (model.ts). */
export const PLAN_STATUS_DRAFT = "draft";
export const PLAN_STATUS_AGREED = "agreed";

/** Версия базиса для селекта: поля BasisVersionItem снимка (api.ts).
 *  Конкретный тип (не BasisVersionItem) — модуль не тянет api.ts: тесты и
 *  UI-потребитель сходятся на этих полях, остальное снимку не нужно. */
export interface BasisVersionEntry {
  load_batch_id: number;
  as_of: string | null;
  loaded_at: string;
  capture_id: number | null;
  plan_status: string | null;
}

/** «базис v101 · 20.11 · сл.54 · черновик» (П.4, чек-лист 34): метка
 *  слепка-основы, дата, статус. Статус — только у экранных версий: черновик
 *  (draft) / согласован (agreed); файловые версии заголовка не имеют —
 *  статус не пишется. Дата — as_of ?? loaded_at (файловые as_of несут не все). */
export function basisSelectOptions(
  versions: BasisVersionEntry[],
): { value: string; label: string }[] {
  return versions.map((v) => {
    const when = (v.as_of ?? v.loaded_at.slice(0, 10)).slice(2, 10).split("-").reverse().join(".");
    const cap = v.capture_id != null ? ` · сл.${v.capture_id}` : "";
    const status =
      v.plan_status === PLAN_STATUS_DRAFT ? " · черновик" : v.plan_status === PLAN_STATUS_AGREED ? " · согласован" : "";
    return {
      value: String(v.load_batch_id),
      label: `базис v${v.load_batch_id} · ${when}${cap}${status}`,
    };
  });
}

/** Экранная запись выбранной версии (поля BasisVersionItem, нужные кнопке). */
export interface DraftVersionEntry {
  plan_version_id: number | null;
  plan_status: string | null;
}

/** 028/П.6 (REQ-6, чек-лист 36): «Согласовать» доступна, когда выбран ЖИВОЙ
 *  ЧЕРНОВИК — экранная версия (plan_version_id есть) со статусом draft.
 *  Согласованная — нет (повтор бессмысленен, сервер лишь идемпотентен);
 *  файловая версия — нет (заголовка нет, согласование — про экранные планы). */
export function canApproveDraft(selVersion: DraftVersionEntry | null): boolean {
  return selVersion?.plan_version_id != null && selVersion.plan_status === PLAN_STATUS_DRAFT;
}

/** 032/П.3 (REQ-3): несохранённое формирование для индикатора — первая пара списка
 *  (сервер отдаёт свежими первыми), НЕ совпадающая с ТЕКУЩИМ формированием
 *  экрана: на своём несохранённом мы уже стоим (scoped-выдача 032/П.2
 *  показывает его входы) — индикатор ведёт к ДРУГОМУ, одним кликом. Текущее
 *  сравнивается по факту снимка (basis.selected / snapshot.capture_id), не по
 *  UI-состоянию селектов. Нет чужих пар — null, индикатор скрыт. */
export function pickUnsavedFormation(
  unsaved: { basis_batch_id: number; capture_id: number }[],
  current: { basis: number | null; capture: number | null },
): { basis_batch_id: number; capture_id: number } | null {
  for (const f of unsaved) {
    if (f.basis_batch_id !== current.basis || f.capture_id !== current.capture) {
      return f;
    }
  }
  return null;
}
