// 028/Э2-1: чистые хелперы тулбара витрины (П.3 селект слепка, П.4 статусы
// базиса, П.6 доступность «Согласовать») — вынесены из Toolbar.tsx (JSX) в
// отдельный модуль ради node --test: состав лейблов и пороги видимости —
// логика экрана, а не рендер (паттерн saveflow.ts из окна 027).
//
// Вход — записи снимка GET /planning/release-plan (api.ts): captures (5
// последних summary с счётчиком планов слепка) и basis.versions (экранные
// записи версий с plan_status/plan_identity). Формат дат — dd.mm от ISO.

/** Опция селекта слепка (П.3): план_count — подсветка «по этому слепку уже
 *  есть план»; серийные поля расширяют ComboboxItem (renderOption читает их). */
export interface CaptureOption {
  value: string;
  /** 035/П.6: СВЁРНУТАЯ метка «15.12 06:03» (дата+время, шапка одной строкой);
   *  полная строка пункта — `full` («сл.NN · дд.мм · чч:мм», renderOption). */
  label: string;
  full: string;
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

/** 035/П.6: свёрнутая метка — «15.12 06:03» (дата и ВРЕМЯ as_of, без сл.NN —
 *  ширина ~110); полная строка пункта — `full` «сл.NN · дд.мм · чч:мм»
 * (034/П.5: счётчик строк убран — «есть план» маркерится точкой в renderOption).
 * Два слепка одной минуты неразличимы — грань принята (свежие сверху). */
export function captureSelectOptions(captures: CaptureListEntry[]): CaptureOption[] {
  return captures.map((c) => {
    const when = `${c.as_of.slice(8, 10)}.${c.as_of.slice(5, 7)}`;
    const time = c.as_of.length > 10 ? ` ${c.as_of.slice(11, 16)}` : "";
    const fullTime = c.as_of.length > 10 ? ` · ${c.as_of.slice(11, 16)}` : "";
    return {
      value: String(c.capture_id),
      label: `${when}${time}`,
      full: `сл.${c.capture_id} · ${when}${fullTime}`,
      capture_id: c.capture_id,
      plan_count: c.plan_count,
    };
  });
}

/** 034/П.5 (REQ-5): состав слепок-списка — последний + слепок выбранной
 *  «Версии» + ЕЩЁ с датой слепка позже даты базиса, итого ≤5. Сервер отдаёт
 *  5 последних принятых summary: правило вырезает из них исторические (факт
 *  старше эталона сравнения — «среза факта под этот план уже нет»); последний
 *  и слепок выбранной версии входят ВСЕГДА (текущий срез витрины обязан быть
 *  выбираем), фильтр — на кандидатах «ещё»; сравнение — ПО ДАТЕ (дд.мм.гггг),
 *  время слепка того же дня не отсекается. Слепок версии вне серверной
 *  пятёрки не показывается (за пределами выдачи — грань записана в заморозке). */
export function snapshotCaptureList(
  captures: CaptureListEntry[],
  opts: { basisAsOf: string | null; versionCaptureId: number | null },
): CaptureListEntry[] {
  if (captures.length === 0) return [];
  const picked: CaptureListEntry[] = [];
  const has = (c: CaptureListEntry) => picked.some((p) => p.capture_id === c.capture_id);
  picked.push(captures[0]);
  const fromVersion =
    opts.versionCaptureId != null
      ? captures.find((c) => c.capture_id === opts.versionCaptureId)
      : undefined;
  if (fromVersion && !has(fromVersion)) picked.push(fromVersion);
  for (const c of captures) {
    if (picked.length >= 5) break;
    if (has(c)) continue;
    if (opts.basisAsOf != null && c.as_of.slice(0, 10) <= opts.basisAsOf.slice(0, 10)) continue;
    picked.push(c);
  }
  return picked.slice(0, 5);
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

/** 036/П.2 (REQ-3): мягкий индикатор «есть свежая версия» у поля «Версия» —
 *  в versions_under снимка есть версия с loaded_at ПОЗЖЕ выбранной (список от
 *  сервера свежими первыми: _versions_under — loaded_at DESC). Выбор версии —
 *  явное решение пользователя (036/П.1: «свежего поверх выбора» не
 *  существует) — точка лишь СООБЩАЕТ, ничего не переключает и не блокирует.
 *  null-выбор («— новая») и пустой список — false; выбранной нет в списке
 *  (запись под чужим базисом) — false: сравнивать не с чем. Аналог
 *  captureIsStale — вычислимо из снимка, без запросов. */
export function versionHasFresher(
  versionsUnder: { load_batch_id: number; loaded_at: string }[],
  selectedId: number | null,
): boolean {
  if (selectedId == null || versionsUnder.length === 0) return false;
  const sel = versionsUnder.find((v) => v.load_batch_id === selectedId);
  if (sel == null) return false;
  return versionsUnder.some((v) => v.loaded_at > sel.loaded_at);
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

/** 034/П.1 (REQ-1): точка статуса версии — ⬤ согласован / ⬡ черновик;
 *  файловые версии (заголовка экранной записи нет) — без точки. ФОРМА точки
 *  различает статус без опоры на цвет (a11y); контраст точки ≥ 3:1,
 *  текста ≥ 4,5:1 (токены --fp-*, проверено в screen.css). */
export const STATUS_DOT = { agreed: "⬤", draft: "⬡" } as const;

/** Слово статуса для тултипа пункта списка (П.1: «tooltip со словом»). */
export const STATUS_WORD: Record<string, string> = {
  [PLAN_STATUS_AGREED]: "согласован",
  [PLAN_STATUS_DRAFT]: "черновик",
};

export function statusDot(planStatus: string | null): string {
  if (planStatus === PLAN_STATUS_AGREED) return STATUS_DOT.agreed;
  if (planStatus === PLAN_STATUS_DRAFT) return STATUS_DOT.draft;
  return "";
}

const ddmmyy = (iso: string) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(2, 4)}`;

/** Опция селекта «Базис»/«Версия» (034/П.1 → 035/П.6 → 033/П.7): label — КОМПАКТНАЯ
 *  метка «v26» / «v26 файл» (ширины ~90/90). 033/REQ-7б: точку статуса (⬤/⬡)
 *  из СТРОКИ метки убрали — в инпуте она была чёрным текстом; зелёная/серая
 *  точка рендерится У ПОЛЯ селекта (Toolbar, .fp-dot-s), в пунктах списка —
 *  как раньше (renderOption из полей опции). Полную однострочную строку
 *  «vNN · дд.мм.гг · сл.NN» рисует renderOption.
 *  035/П.1: файловые (заголовка нет) — пометка «файл», БЕЗ точки статуса.
 *  Дата — as_of ?? loaded_at (файловые as_of несут не все). */
export interface VersionOption {
  value: string;
  label: string;
  load_batch_id: number;
  when: string;
  capture_id: number | null;
  status: string | null;
  /** «— новая (чистый лист)» (только список «Версии»). */
  isNew?: boolean;
}

export function versionSelectOptions(versions: BasisVersionEntry[]): VersionOption[] {
  return versions.map((v) => {
    const date = v.as_of ?? v.loaded_at.slice(0, 10);
    const file = v.plan_status == null;
    return {
      value: String(v.load_batch_id),
      label: `v${v.load_batch_id}${file ? " файл" : ""}`,
      load_batch_id: v.load_batch_id,
      when: ddmmyy(date),
      capture_id: v.capture_id,
      status: v.plan_status,
    };
  });
}

/** Значение строки «— новая (чистый лист)» (список «Версии», 034/П.1). */
export const NEW_VERSION_VALUE = "new";

/** Свежая версия из 409 stale_basis (035/П.5): load_batch ответа — основа для
 *  синтеза опции «Версии», когда та вне отфильтрованного списка оси (черновик
 *  под чужим базисом — в списке «Базис» черновиков нет, 035/П.1). */
export interface FreshVersionEntry {
  load_batch_id: number;
  loaded_at: string;
}

/** Список «Версии» (034/П.1/П.2, REQ-1): «— новая (чистый лист)» ПЕРВОЙ
 *  строкой, далее рабочие версии выбранного эталона (новые сверху — серверский
 *  порядок versions_under); если действующая «Версия» НЕ под эталоном
 *  (stale-переключение на свежую версию ОСИ — она может быть записана под
 *  чужим эталоном), её опция синтезируется из списка оси либо из `extra`
 *  (409 fresh_load_batch — черновики в списке оси скрыты), иначе селект
 *  показал бы пусто. Свёрнутая метка «новой» — «новая» (приглушённо, бриф);
 *  renderOption развернёт «— новая (чистый лист)». */
export function versionListOptions(
  under: BasisVersionEntry[],
  currentId: number | null,
  axis: BasisVersionEntry[],
  extra?: FreshVersionEntry | null,
): VersionOption[] {
  const options = versionSelectOptions(under);
  if (currentId != null && !options.some((o) => o.value === String(currentId))) {
    const fromAxis = axis.find((v) => v.load_batch_id === currentId);
    if (fromAxis != null) {
      options.push(versionSelectOptions([fromAxis])[0]);
    } else if (extra != null && extra.load_batch_id === currentId) {
      options.push({
        value: String(extra.load_batch_id),
        label: `v${extra.load_batch_id}`,
        load_batch_id: extra.load_batch_id,
        when: ddmmyy(extra.loaded_at.slice(0, 10)),
        capture_id: null,
        status: null,
      });
    }
  }
  return [
    {
      value: NEW_VERSION_VALUE,
      label: "новая",
      load_batch_id: 0,
      when: "",
      capture_id: null,
      status: null,
      isNew: true,
    },
    ...options,
  ];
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
