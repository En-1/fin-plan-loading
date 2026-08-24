import {
  Accordion,
  Alert,
  Badge,
  Button,
  FileInput,
  Group,
  Loader,
  NumberInput,
  Paper,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { IconAlertCircle, IconDownload, IconUpload } from "@tabler/icons-react";
import { useEffect, useState } from "react";

import {
  downloadPlanTemplate,
  getPlanDictionaries,
  loadPlanOutput,
  reconcilePlanOutput,
  type PlanDictionaries,
  type PlanLoadResult,
  type ReconcileReport,
} from "../api";

// Наиболее частый повторяющийся сценарий загрузки — по умолчанию выбран этот вид плана (F7.2).
const DEFAULT_PLAN_KIND_CODE = "Оперативный";

// F9.3/FR-001: привычный сценарий не должен меняться — показатель по умолчанию тот же, что был
// единственным до этой задачи.
const DEFAULT_INDICATOR_CODE = "План выпуска";

type Stage = "idle" | "loading" | "reconciling" | "done" | "error";

interface FormState {
  file: File | null;
  year: number;
  planKind: string;
  indicator: string;
  asOf: string;
}

function emptyForm(): FormState {
  return { file: null, year: new Date().getFullYear(), planKind: "", indicator: "", asOf: "" };
}

function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** Отчёт сверки: контрольные суммы, свёрнутые в сводку, кроме тех, что вне допуска. */
function AggregateChecksSummary({ report }: { report: ReconcileReport }) {
  const checks = report.aggregate_checks;
  if (checks.length === 0) {
    return <Text c="dimmed">Контрольных сумм в файле нет (0 проверок).</Text>;
  }
  const outOfTolerance = checks.filter((c) => !c.within_tolerance);

  return (
    <Stack gap="sm">
      <Text>
        Выполнено проверок: {checks.length}, вне допуска:{" "}
        <Text span c={outOfTolerance.length > 0 ? "red" : "green"} fw={600}>
          {outOfTolerance.length}
        </Text>
      </Text>

      {outOfTolerance.length > 0 && (
        <Table striped withTableBorder>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Проверка</Table.Th>
              <Table.Th>Место</Table.Th>
              <Table.Th>Ожидалось</Table.Th>
              <Table.Th>Факт</Table.Th>
              <Table.Th>Отклонение</Table.Th>
              <Table.Th>Допуск</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {outOfTolerance.map((c, i) => (
              <Table.Tr key={i}>
                <Table.Td>{c.label}</Table.Td>
                <Table.Td>
                  {c.sheet} / {c.row} / {c.column}
                </Table.Td>
                <Table.Td>{c.expected}</Table.Td>
                <Table.Td>{c.actual}</Table.Td>
                <Table.Td>{c.delta}</Table.Td>
                <Table.Td>{c.tolerance}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      <Accordion variant="contained">
        <Accordion.Item value="all-checks">
          <Accordion.Control>Показать все контрольные суммы ({checks.length})</Accordion.Control>
          <Accordion.Panel>
            <Table striped withTableBorder>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Проверка</Table.Th>
                  <Table.Th>Место</Table.Th>
                  <Table.Th>Ожидалось</Table.Th>
                  <Table.Th>Факт</Table.Th>
                  <Table.Th>Отклонение</Table.Th>
                  <Table.Th>Допуск</Table.Th>
                  <Table.Th>Статус</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {checks.map((c, i) => (
                  <Table.Tr key={i}>
                    <Table.Td>{c.label}</Table.Td>
                    <Table.Td>
                      {c.sheet} / {c.row} / {c.column}
                    </Table.Td>
                    <Table.Td>{c.expected}</Table.Td>
                    <Table.Td>{c.actual}</Table.Td>
                    <Table.Td>{c.delta}</Table.Td>
                    <Table.Td>{c.tolerance}</Table.Td>
                    <Table.Td>
                      {c.within_tolerance ? (
                        <Badge color="green" variant="light">В допуске</Badge>
                      ) : (
                        <Badge color="red" variant="light">Вне допуска</Badge>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>
    </Stack>
  );
}

function ReconcileReportView({
  report,
  measureLabel,
}: {
  report: ReconcileReport;
  measureLabel: (code: string) => string;
}) {
  return (
    <Paper withBorder p="md" radius="md">
      <Stack gap="md">
        <Group justify="space-between">
          <Title order={5}>Отчёт сверки</Title>
          {report.status === "match" ? (
            <Badge color="green" size="lg">Совпадает</Badge>
          ) : (
            <Badge color="red" size="lg">Есть расхождения</Badge>
          )}
        </Group>

        <Text size="sm" c="dimmed">
          Строк в источнике: {report.row_count.source_count}, в регистре:{" "}
          {report.row_count.load_batch_row_count}
          {!report.row_count.match && " — не совпадает"}
        </Text>

        {report.row_discrepancies.length > 0 && (
          <div>
            <Text fw={600} mb="xs">
              Построчные расхождения ({report.row_discrepancies.length})
            </Text>
            <Table striped withTableBorder>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Место</Table.Th>
                  <Table.Th>Период</Table.Th>
                  <Table.Th>Направление</Table.Th>
                  <Table.Th>Группа</Table.Th>
                  <Table.Th>Мера</Table.Th>
                  <Table.Th>Ожидалось</Table.Th>
                  <Table.Th>Факт</Table.Th>
                  <Table.Th>Отклонение</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {report.row_discrepancies.map((d, i) => (
                  <Table.Tr key={i}>
                    <Table.Td>
                      {d.sheet} / {d.row} / {d.column}
                    </Table.Td>
                    <Table.Td>{d.period}</Table.Td>
                    <Table.Td>{d.direction_code}</Table.Td>
                    <Table.Td>{d.analytic_group_code}</Table.Td>
                    <Table.Td>{measureLabel(d.measure_code)}</Table.Td>
                    <Table.Td>{d.expected ?? "—"}</Table.Td>
                    <Table.Td>{d.actual ?? "—"}</Table.Td>
                    <Table.Td>{d.delta ?? "—"}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </div>
        )}

        <div>
          <Text fw={600} mb="xs">Контрольные суммы</Text>
          <AggregateChecksSummary report={report} />
        </div>
      </Stack>
    </Paper>
  );
}

export default function PlanLoadPage() {
  const [dictionaries, setDictionaries] = useState<PlanDictionaries | null>(null);
  const [dictError, setDictError] = useState("");

  const [form, setForm] = useState<FormState>(emptyForm);
  const [fieldErrors, setFieldErrors] = useState<{
    file?: string;
    year?: string;
    planKind?: string;
    indicator?: string;
  }>({});

  const [stage, setStage] = useState<Stage>("idle");
  const [loadResult, setLoadResult] = useState<PlanLoadResult | null>(null);
  const [loadError, setLoadError] = useState("");
  const [reconcileReport, setReconcileReport] = useState<ReconcileReport | null>(null);
  const [reconcileError, setReconcileError] = useState("");
  const [downloadingTemplate, setDownloadingTemplate] = useState(false);
  const [templateError, setTemplateError] = useState("");

  useEffect(() => {
    getPlanDictionaries()
      .then((d) => {
        setDictionaries(d);
        // По умолчанию — «Оперативный» (наиболее частый сценарий, FR-005); если такого активного
        // значения нет — прежний фолбэк (первое активное по code). Только активное — иначе в
        // форме окажется код, отсутствующий среди опций Select, и уйдёт на сервер как "пустой".
        const active = d.plan_kind.filter((i) => i.is_active);
        const preferred =
          active.find((i) => i.code === DEFAULT_PLAN_KIND_CODE) ?? active[0];
        if (preferred) setForm((prev) => ({ ...prev, planKind: preferred.code }));

        // F9.3/FR-001: показатель по умолчанию — «План выпуска» (привычный сценарий не меняется).
        const activeIndicators = d.indicator.filter((i) => i.is_active);
        const preferredIndicator =
          activeIndicators.find((i) => i.code === DEFAULT_INDICATOR_CODE) ?? activeIndicators[0];
        if (preferredIndicator) {
          setForm((prev) => ({ ...prev, indicator: preferredIndicator.code }));
        }
      })
      .catch((e: unknown) => setDictError(errorMessage(e)));
  }, []);

  const busy = stage === "loading" || stage === "reconciling";

  async function handleDownloadTemplate() {
    if (!form.planKind || !form.indicator) return;
    setDownloadingTemplate(true);
    setTemplateError("");
    try {
      await downloadPlanTemplate(form.planKind, form.indicator);
    } catch (e) {
      setTemplateError(errorMessage(e));
    } finally {
      setDownloadingTemplate(false);
    }
  }

  function validate(): boolean {
    const errors: { file?: string; year?: string; planKind?: string; indicator?: string } = {};
    if (!form.file) errors.file = "Выберите файл плана (.xlsx)";
    if (!Number.isInteger(form.year) || form.year < 2000 || form.year > 2100) {
      errors.year = "Год должен быть целым числом от 2000 до 2100";
    }
    if (!form.planKind) errors.planKind = "Выберите вид плана";
    // Найдено /speckit-review, S4: без явной проверки пустой показатель (справочник пуст/весь
    // неактивен — тот же теоретический край, что уже допускает вид плана) уходил бы на сервер как
    // indicator="" и возвращался сырым 422 вместо понятной ошибки поля.
    if (!form.indicator) errors.indicator = "Выберите показатель";
    setFieldErrors(errors);
    return Object.keys(errors).length === 0;
  }

  async function handleSubmit() {
    if (!validate() || !form.file) return;
    const file = form.file;

    setStage("loading");
    setLoadError("");
    setReconcileError("");
    setLoadResult(null);
    setReconcileReport(null);

    let result: PlanLoadResult;
    try {
      result = await loadPlanOutput({
        file,
        year: form.year,
        planKind: form.planKind,
        indicator: form.indicator,
        asOf: form.asOf || undefined,
      });
    } catch (e) {
      setLoadError(errorMessage(e));
      setStage("error");
      return;
    }

    setLoadResult(result);
    setStage("reconciling");
    try {
      const report = await reconcilePlanOutput(file, result.load_batch_id);
      setReconcileReport(report);
      setStage("done");
    } catch (e) {
      // Версия УЖЕ загружена (result показан отдельно) — сверка не выполнена, это не потеря
      // результата загрузки, а отдельный отказ (edge case спеки US1/US2).
      setReconcileError(errorMessage(e));
      setStage("error");
    }
  }

  const planKindOptions = (dictionaries?.plan_kind ?? [])
    .filter((i) => i.is_active)
    .map((i) => ({ value: i.code, label: i.name }));

  // F9.3/FR-001: селектор показателя — значения из /dictionaries, тот же принцип, что вид плана.
  const indicatorOptions = (dictionaries?.indicator ?? [])
    .filter((i) => i.is_active)
    .map((i) => ({ value: i.code, label: i.name }));

  // F9.3/FR-016: подпись меры для колонки «Мера» отчёта сверки — из уже загруженного справочника
  // (R9), код как надёжный фолбэк.
  function measureLabel(code: string): string {
    return dictionaries?.measure.find((m) => m.code === code)?.name ?? code;
  }

  return (
    <Stack gap="md" maw={900}>
      <Title order={3}>Загрузка плана</Title>

      {dictError && (
        <Alert color="red" icon={<IconAlertCircle size={16} />} title="Справочники недоступны">
          {dictError}
        </Alert>
      )}

      {templateError && (
        <Alert color="red" icon={<IconAlertCircle size={16} />} title="Не удалось скачать шаблон">
          {templateError}
        </Alert>
      )}

      <Paper withBorder p="md" radius="md">
        <Stack gap="md">
          <FileInput
            label="Файл плана"
            description="Утверждённый Excel-план (.xlsx)"
            placeholder="Выберите файл"
            accept=".xlsx"
            withAsterisk
            error={fieldErrors.file}
            value={form.file}
            onChange={(file) => setForm((prev) => ({ ...prev, file }))}
            leftSection={<IconUpload size={16} />}
            disabled={busy}
          />
          <Group grow>
            <NumberInput
              label="Год планового периода"
              withAsterisk
              min={2000}
              max={2100}
              error={fieldErrors.year}
              value={form.year}
              onChange={(v) => setForm((prev) => ({ ...prev, year: typeof v === "number" ? v : 0 }))}
              disabled={busy}
            />
            <Select
              label="Вид плана"
              withAsterisk
              error={fieldErrors.planKind}
              data={planKindOptions}
              value={form.planKind}
              onChange={(v) => setForm((prev) => ({ ...prev, planKind: v ?? "" }))}
              allowDeselect={false}
              disabled={busy || planKindOptions.length === 0}
              placeholder={dictionaries ? undefined : "Загрузка…"}
            />
            <Select
              label="Показатель"
              withAsterisk
              error={fieldErrors.indicator}
              data={indicatorOptions}
              value={form.indicator}
              onChange={(v) => setForm((prev) => ({ ...prev, indicator: v ?? "" }))}
              allowDeselect={false}
              disabled={busy || indicatorOptions.length === 0}
              placeholder={dictionaries ? undefined : "Загрузка…"}
            />
            <TextInput
              type="date"
              label="Дата версии плана (as_of)"
              description="Необязательно — перекрывает дату из файла"
              value={form.asOf}
              onChange={(e) => setForm((prev) => ({ ...prev, asOf: e.currentTarget.value }))}
              disabled={busy}
            />
          </Group>

          <Group>
            <Button onClick={() => void handleSubmit()} loading={busy} disabled={!dictionaries}>
              Загрузить
            </Button>
            <Button
              variant="default"
              leftSection={<IconDownload size={16} />}
              onClick={() => void handleDownloadTemplate()}
              loading={downloadingTemplate}
              disabled={!form.planKind}
            >
              Скачать шаблон
            </Button>
            {busy && (
              <Group gap="xs">
                <Loader size="sm" />
                <Text size="sm" c="dimmed">
                  {stage === "loading" ? "Загружаем план…" : "Выполняем сверку…"}
                </Text>
              </Group>
            )}
          </Group>
        </Stack>
      </Paper>

      {loadError && (
        <Alert color="red" icon={<IconAlertCircle size={16} />} title="Загрузка отклонена">
          {loadError}
        </Alert>
      )}

      {loadResult && (
        <Paper withBorder p="md" radius="md">
          <Stack gap="xs">
            <Title order={5}>Версия загружена</Title>
            <Text size="sm">Идентификатор версии: {loadResult.load_batch_id}</Text>
            <Text size="sm">Показатель: {loadResult.indicator}</Text>
            <Text size="sm">Загружено строк: {loadResult.row_count}</Text>
            <Text size="sm">Загружено: {loadResult.loaded_at}</Text>
            <Text size="sm">Дата версии плана: {loadResult.as_of ?? "не указана"}</Text>
            {loadResult.skipped_preamble.length > 0 && (
              <Text size="sm">
                Пропущена преамбула перед первым блоком: {loadResult.skipped_preamble.join(", ")}
              </Text>
            )}
            {/* FR-015: нулевой счётчик не показывается вовсе — иначе оператор привыкнет к
                постоянно видимому «0» и перестанет обращать на индикатор внимание. */}
            {loadResult.negative_margin_rows > 0 && (
              <Text size="sm">
                Строк с отрицательной маржой: {loadResult.negative_margin_rows}
              </Text>
            )}
          </Stack>
        </Paper>
      )}

      {reconcileError && (
        <Alert color="orange" icon={<IconAlertCircle size={16} />} title="Сверка не выполнена">
          {reconcileError}
        </Alert>
      )}

      {reconcileReport && (
        <ReconcileReportView report={reconcileReport} measureLabel={measureLabel} />
      )}
    </Stack>
  );
}
