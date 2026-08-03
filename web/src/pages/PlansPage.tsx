import {
  Alert,
  Badge,
  Button,
  Group,
  Loader,
  Pagination,
  Paper,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { IconAlertCircle, IconDownload } from "@tabler/icons-react";
import { useEffect, useState } from "react";

import {
  downloadBatchesExport,
  getBatchRows,
  getLoadBatches,
  type BatchRowsPage,
  type BatchSummary,
} from "../api";

const ROW_PAGE_SIZE = 100;

function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function BatchSummaryCard({ batch }: { batch: BatchSummary }) {
  return (
    <Paper withBorder p="sm" radius="md">
      <Stack gap={2}>
        <Group justify="space-between" wrap="nowrap">
          <Text fw={600}>Версия {batch.id}</Text>
          <Badge variant="light">{batch.row_count} строк</Badge>
        </Group>
        <Text size="sm" c="dimmed">{batch.source_file}</Text>
        <Text size="sm">
          {batch.param_plan_kind}, {batch.param_year}
          {batch.as_of ? ` · на ${batch.as_of}` : ""}
        </Text>
        <Text size="xs" c="dimmed">
          {batch.loaded_at} · {batch.loaded_by}
        </Text>
      </Stack>
    </Paper>
  );
}

export default function PlansPage() {
  const [versionCount, setVersionCount] = useState<1 | 2 | 3>(1);
  const [batches, setBatches] = useState<BatchSummary[] | null>(null);
  const [offset, setOffset] = useState(0);
  const [rowsPage, setRowsPage] = useState<BatchRowsPage | null>(null);

  const [loadingBatches, setLoadingBatches] = useState(true);
  const [loadingRows, setLoadingRows] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");

  // Резолв «последних N» — при монтировании и при смене N. Пагинация таблицы сбрасывается,
  // иначе можно оказаться на несуществующей странице нового набора строк (edge case спеки).
  useEffect(() => {
    let cancelled = false;
    setLoadingBatches(true);
    setError("");
    getLoadBatches(versionCount)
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
  }, [versionCount]);

  // Строки закреплённых версий — batches.id ЗАКРЕПЛЕНЫ резолвом выше, не пересчитываются здесь.
  // Смена offset (переключение страницы) НЕ трогает сводку версий (US3, сценарий 2 спеки).
  useEffect(() => {
    if (!batches || batches.length === 0) {
      setRowsPage(null);
      return;
    }
    const batchIds = batches.map((b) => b.id);
    let cancelled = false;
    setLoadingRows(true);
    getBatchRows(batchIds, ROW_PAGE_SIZE, offset)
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
  }, [batches, offset]);

  async function handleDownload() {
    if (!batches || batches.length === 0) return;
    setDownloading(true);
    setError("");
    try {
      await downloadBatchesExport(batches.map((b) => b.id));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setDownloading(false);
    }
  }

  const totalPages = rowsPage ? Math.max(1, Math.ceil(rowsPage.total / ROW_PAGE_SIZE)) : 1;
  const currentPage = Math.floor(offset / ROW_PAGE_SIZE) + 1;

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={3}>Загруженные планы</Title>
        <Group gap="sm">
          <Text size="sm" c="dimmed">Показать последних загрузок:</Text>
          <SegmentedControl
            value={String(versionCount)}
            onChange={(v) => setVersionCount(Number(v) as 1 | 2 | 3)}
            data={["1", "2", "3"]}
            disabled={loadingBatches}
          />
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
          Загрузок пока нет — загрузите план на странице «Загрузка плана».
        </Text>
      ) : (
        batches && (
          <>
            <SimpleGrid cols={{ base: 1, sm: batches.length }}>
              {batches.map((b) => (
                <BatchSummaryCard key={b.id} batch={b} />
              ))}
            </SimpleGrid>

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
                      <Table.Th>Вид плана</Table.Th>
                      <Table.Th>Направление</Table.Th>
                      <Table.Th>Аналитическая группа</Table.Th>
                      <Table.Th>Масса, г</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {rowsPage.items.map((row, i) => (
                      <Table.Tr key={i}>
                        <Table.Td>{row.load_batch_id}</Table.Td>
                        <Table.Td>{row.loaded_at}</Table.Td>
                        <Table.Td>{row.period}</Table.Td>
                        <Table.Td>{row.plan_kind_code}</Table.Td>
                        <Table.Td>{row.direction_code}</Table.Td>
                        <Table.Td>
                          {row.analytic_group_code} — {row.analytic_group_name}
                        </Table.Td>
                        <Table.Td>{row.mass_g}</Table.Td>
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
