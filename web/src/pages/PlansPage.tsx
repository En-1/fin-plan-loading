import {
  Alert,
  Badge,
  Button,
  Group,
  Loader,
  Pagination,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconAlertCircle, IconDownload } from "@tabler/icons-react";
import { useEffect, useMemo, useState } from "react";

import {
  downloadBatchesExport,
  getBatchRows,
  getLoadBatches,
  getPlanDictionaries,
  type BatchFilters,
  type BatchRowsPage,
  type BatchSummary,
  type MeasureCode,
  type PlanDictionaries,
  type PlanRow,
} from "../api";
import { formatMeasureValue, measureColumnsForIndicators } from "../planColumns";

const ROW_PAGE_SIZE = 100;

// Значение фильтра "" означает "без ограничения" (все виды плана / все показатели) — FR-007.
const ALL_FILTER_VALUE = "";

function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** Только дата (yyyy-mm-dd) из ISO datetime — время не нужно в таблице (FR-013). */
function formatDateOnly(iso: string): string {
  return iso.slice(0, 10);
}

function BatchSummaryCard({ batch }: { batch: BatchSummary }) {
  return (
    <Paper withBorder p="sm" radius="md">
      <Stack gap={2}>
        <Group justify="space-between" wrap="nowrap">
          <Text fw={600}>Версия {batch.id}</Text>
          {/* F10: бейдж «строки удалены» вместо числа строк, а не рядом с ним — иначе
              «3 строки» на очищенной версии читалось бы как «строки есть». Число объявленных
              при загрузке строк остаётся в подписи ниже: оно не исчезает, оно перестаёт быть
              ответом на вопрос «сколько строк можно посмотреть». */}
          {batch.rows_purged_at ? (
            <Badge variant="light" color="orange">строки удалены</Badge>
          ) : (
            <Badge variant="light">{batch.row_count} строк</Badge>
          )}
        </Group>
        <Text size="sm" c="dimmed">{batch.source_file}</Text>
        <Text size="sm">
          {/* F9.3/FR-019: показатель версии — видно на карточке, не только в таблице строк ниже.
              Обычно один элемент; при рассинхроне (FR-020) — все встреченные, через запятую. */}
          {batch.indicator_names.join(", ") || "показатель неизвестен"}
        </Text>
        <Text size="sm">
          {batch.param_plan_kind}, {batch.param_year}
          {batch.as_of ? ` · на ${batch.as_of}` : ""}
        </Text>
        <Text size="xs" c="dimmed">
          {batch.loaded_at} · {batch.loaded_by}
        </Text>
        {batch.rows_purged_at && (
          <Text size="xs" c="dimmed">
            {batch.row_count} строк при загрузке · удалены {batch.rows_purged_at}
          </Text>
        )}
      </Stack>
    </Paper>
  );
}

export default function PlansPage() {
  const [versionCount, setVersionCount] = useState<1 | 2 | 3>(1);
  const [planKindFilter, setPlanKindFilter] = useState(ALL_FILTER_VALUE);
  const [indicatorFilter, setIndicatorFilter] = useState(ALL_FILTER_VALUE);
  const [dictionaries, setDictionaries] = useState<PlanDictionaries | null>(null);

  const [batches, setBatches] = useState<BatchSummary[] | null>(null);
  const [offset, setOffset] = useState(0);
  const [rowsPage, setRowsPage] = useState<BatchRowsPage | null>(null);

  const [loadingBatches, setLoadingBatches] = useState(true);
  const [loadingRows, setLoadingRows] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");

  const filters: BatchFilters = {
    planKind: planKindFilter || undefined,
    indicatorCode: indicatorFilter || undefined,
  };

  // F9.3/Р2/Р4: состав столбцов мер — из данных отобранных ВЕРСИЙ (не текущей страницы строк,
  // чтобы состав не «мигал» между страницами пагинации одной и той же версии), контракт —
  // specs/012-interfeys-mery-vid-dogovora/contracts/measure-column-selection-rule.md.
  const measureColumns = useMemo(
    () =>
      measureColumnsForIndicators(
        dictionaries?.measure ?? [],
        dictionaries?.indicator_measure ?? [],
        (batches ?? []).flatMap((b) => b.indicator_codes),
      ),
    [dictionaries, batches],
  );

  // Найдено /speckit-review, N2: `code` — код из динамически выбранной колонки меры
  // (`measureColumns`), всегда одно из четырёх полей `PlanRow` — уже мер (не произвольная строка),
  // поэтому узкий каст к `MeasureCode` честнее `unknown`-каста ко всему объекту.
  function measureCellValue(row: PlanRow, code: string): string | null {
    return row[code as MeasureCode];
  }

  // Списки для фильтров — тот же GET, что уже использует страница загрузки. Недоступность
  // справочников не блокирует просмотр: фильтры просто останутся с одним вариантом «Все».
  useEffect(() => {
    getPlanDictionaries()
      .then(setDictionaries)
      .catch(() => {
        /* фильтры — вспомогательная возможность, не критична для основного просмотра */
      });
  }, []);

  // Резолв «последних N, подходящих под фильтр» — при монтировании, смене N и смене фильтров
  // (FR-008: N считается СРЕДИ подходящих версий). Пагинация таблицы сбрасывается — иначе можно
  // оказаться на несуществующей странице нового набора строк (edge case спеки).
  useEffect(() => {
    let cancelled = false;
    setLoadingBatches(true);
    setError("");
    getLoadBatches(versionCount, filters)
      .then((result) => {
        if (cancelled) return;
        setBatches(result);
        setOffset(0);
        // Иначе на экране на миг совмещаются новые карточки версий и таблица строк ПРЕЖНЕГО
        // набора batch_ids — тот же рассинхрон «показано», от которого R4 защищает скачивание.
        setRowsPage(null);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(errorMessage(e));
      })
      .finally(() => {
        if (!cancelled) setLoadingBatches(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- filters производны от этих же примитивов
  }, [versionCount, planKindFilter, indicatorFilter]);

  // Строки закреплённых версий — batches.id ЗАКРЕПЛЕНЫ резолвом выше, не пересчитываются здесь.
  // Зависимость ТОЛЬКО от [batches, offset] — НЕ от planKindFilter/indicatorFilter напрямую:
  // смена фильтра уже меняет batches (эффект резолва выше сбрасывает rowsPage=null и обновляет
  // batches), что само перезапустит этот эффект с уже согласованными id и АКТУАЛЬНЫМИ filters
  // (замыкание берёт их из состояния на момент запуска). Если добавить фильтры в зависимости
  // здесь напрямую, эффект успевал бы выстрелить со СТАРЫМИ batchIds и НОВЫМ фильтром до того,
  // как резолв версий обновит batches — окно рассинхрона показанного (FR-010).
  useEffect(() => {
    if (!batches || batches.length === 0) {
      setRowsPage(null);
      return;
    }
    const batchIds = batches.map((b) => b.id);
    let cancelled = false;
    setLoadingRows(true);
    getBatchRows(batchIds, ROW_PAGE_SIZE, offset, filters)
      .then((page) => {
        if (!cancelled) setRowsPage(page);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(errorMessage(e));
      })
      .finally(() => {
        if (!cancelled) setLoadingRows(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- см. комментарий выше: намеренно
  }, [batches, offset]);

  async function handleDownload() {
    if (!batches || batches.length === 0) return;
    setDownloading(true);
    setError("");
    try {
      // Те же закреплённые id И те же фильтры, что сейчас применены на экране (FR-010) — не
      // новый резолв «последних N» и не отдельный набор условий для файла.
      await downloadBatchesExport(batches.map((b) => b.id), filters);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setDownloading(false);
    }
  }

  const totalPages = rowsPage ? Math.max(1, Math.ceil(rowsPage.total / ROW_PAGE_SIZE)) : 1;
  const currentPage = Math.floor(offset / ROW_PAGE_SIZE) + 1;

  const planKindFilterOptions = [
    { value: ALL_FILTER_VALUE, label: "Все" },
    ...(dictionaries?.plan_kind ?? [])
      .filter((i) => i.is_active)
      .map((i) => ({ value: i.code, label: i.name })),
  ];
  const indicatorFilterOptions = [
    { value: ALL_FILTER_VALUE, label: "Все" },
    ...(dictionaries?.indicator ?? [])
      .filter((i) => i.is_active)
      .map((i) => ({ value: i.code, label: i.name })),
  ];

  return (
    <Stack gap="md">
      <Group justify="space-between" wrap="wrap">
        <Title order={3}>Загруженные планы</Title>
        <Group gap="sm" wrap="wrap">
          <Select
            label="Вид плана"
            data={planKindFilterOptions}
            value={planKindFilter}
            onChange={(v) => setPlanKindFilter(v ?? ALL_FILTER_VALUE)}
            allowDeselect={false}
            w={180}
          />
          <Select
            label="Показатель"
            data={indicatorFilterOptions}
            value={indicatorFilter}
            onChange={(v) => setIndicatorFilter(v ?? ALL_FILTER_VALUE)}
            allowDeselect={false}
            w={180}
          />
          <Stack gap={4}>
            <Text size="sm" c="dimmed">Показать последних загрузок</Text>
            <SegmentedControl
              value={String(versionCount)}
              onChange={(v) => setVersionCount(Number(v) as 1 | 2 | 3)}
              data={["1", "2", "3"]}
              disabled={loadingBatches}
            />
          </Stack>
        </Group>
      </Group>

      {error && (
        <Alert color="red" icon={<IconAlertCircle size={16} />} title="Не удалось загрузить данные">
          {error}
        </Alert>
      )}

      {loadingBatches ? (
        <Group justify="center" p="xl"><Loader /></Group>
      ) : batches && batches.length === 0 ? (
        <Text c="dimmed" ta="center" p="xl">
          {planKindFilter || indicatorFilter
            ? "Нет загрузок, подходящих под выбранные фильтры."
            : "Загрузок пока нет — загрузите план на странице «Загрузка плана»."}
        </Text>
      ) : (
        batches && (
          <>
            <SimpleGrid cols={{ base: 1, sm: batches.length }}>
              {batches.map((b) => (
                <BatchSummaryCard key={b.id} batch={b} />
              ))}
            </SimpleGrid>

            {/* F10/S6 ревью: без этого выбор очищенной версии давал ПУСТУЮ таблицу без
                объяснения — то самое «неотличимо от пустой версии», от которого фича защищает
                API (`purged_batch_ids`). Бейджа на карточке недостаточно: смотрят на таблицу. */}
            {rowsPage && rowsPage.purged_batch_ids.length > 0 && (
              <Alert color="orange" icon={<IconAlertCircle size={16} />}>
                Строки {rowsPage.purged_batch_ids.length === 1 ? "версии" : "версий"}{" "}
                {rowsPage.purged_batch_ids.join(", ")} удалены — в таблице и в выгрузке их нет.
                Метаданные версии сохранены; кортежи этой загрузки вернулись к предыдущей версии
                или исчезли из плана.
              </Alert>
            )}

            <Group justify="space-between">
              <Text size="sm" c="dimmed">
                {rowsPage ? `Всего строк: ${rowsPage.total}` : ""}
              </Text>
              <Button
                leftSection={<IconDownload size={16} />}
                onClick={() => void handleDownload()}
                loading={downloading}
              >
                Скачать
              </Button>
            </Group>

            {loadingRows && !rowsPage ? (
              <Group justify="center" p="xl"><Loader /></Group>
            ) : rowsPage && (
              <>
                <Table striped highlightOnHover withTableBorder>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Версия</Table.Th>
                      <Table.Th>Дата загрузки</Table.Th>
                      <Table.Th>Период</Table.Th>
                      <Table.Th>Показатель</Table.Th>
                      <Table.Th>Вид плана</Table.Th>
                      <Table.Th>Направление</Table.Th>
                      <Table.Th>Аналитическая группа</Table.Th>
                      {/* F9.3/R10: безусловно, независимо от показателя — код=имя, как plan_kind/direction. */}
                      <Table.Th>Вид договора</Table.Th>
                      {measureColumns.map((column) => (
                        <Table.Th key={column.code}>{column.name}</Table.Th>
                      ))}
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {rowsPage.items.map((row, i) => (
                      <Table.Tr key={i}>
                        <Table.Td>{row.load_batch_id}</Table.Td>
                        <Table.Td>{formatDateOnly(row.loaded_at)}</Table.Td>
                        <Table.Td>{row.period}</Table.Td>
                        <Table.Td>{row.indicator_name}</Table.Td>
                        <Table.Td>{row.plan_kind_code}</Table.Td>
                        <Table.Td>{row.direction_code}</Table.Td>
                        <Table.Td>{row.analytic_group_name}</Table.Td>
                        <Table.Td>{row.contract_type_code}</Table.Td>
                        {measureColumns.map((column) => (
                          <Table.Td key={column.code}>
                            {formatMeasureValue(measureCellValue(row, column.code))}
                          </Table.Td>
                        ))}
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>

                {totalPages > 1 && (
                  <Group justify="center">
                    <Pagination
                      total={totalPages}
                      value={currentPage}
                      onChange={(page) => setOffset((page - 1) * ROW_PAGE_SIZE)}
                      disabled={loadingRows}
                    />
                  </Group>
                )}
              </>
            )}
          </>
        )
      )}
    </Stack>
  );
}
