import { Alert, Badge, Button, Group, Loader, Paper, Stack, Text, Title } from "@mantine/core";
import { IconAlertCircle, IconRefresh } from "@tabler/icons-react";
import { useCallback, useEffect, useState } from "react";

import { getReleasePlan, type ReleasePlanSnapshot } from "../api";

/** Экран «План выпуска» (Э2-1): стр. 1 «Планирование» и стр. 2 «Сравнение итогов».
 *  Каркас П.1 окна 024: шапка со слепком/версией и состояния витрины; таблицы,
 *  ввод, запись входов и экспорт добавляются следующими пачками. */
export default function PlanOutputPage() {
  const [snapshot, setSnapshot] = useState<ReleasePlanSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Параметры по умолчанию — ФД §6: старт = текущий месяц, горизонт 4, базис — последний.
      setSnapshot(await getReleasePlan({ horizon: 4 }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const title = (
    <Group justify="space-between" wrap="wrap" gap="sm" mb="xs">
      <Title order={3}>План выпуска</Title>
      <Group gap="xs" wrap="wrap">
        {snapshot?.snapshot ? (
          <Badge variant="light" color="teal">
            слепок #{snapshot.snapshot.capture_id} от {snapshot.snapshot.as_of.slice(0, 16)}
          </Badge>
        ) : (
          !loading && <Badge variant="light" color="gray">слепок: —</Badge>
        )}
        {snapshot?.basis.selected && (
          <Badge variant="light" color="indigo">
            базис: {snapshot.basis.selected.param_plan_kind} v{snapshot.basis.selected.load_batch_id}
          </Badge>
        )}
      </Group>
    </Group>
  );

  if (loading) {
    return (
      <Stack gap="sm">
        {title}
        <Paper withBorder p="xl" radius="md">
          <Group gap="sm">
            <Loader size="sm" />
            <Text c="dimmed" size="sm">
              Читаю согласованный снимок операндов…
            </Text>
          </Group>
        </Paper>
      </Stack>
    );
  }

  if (error) {
    return (
      <Stack gap="sm">
        {title}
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
              onClick={() => void reload()}
            >
              Повторить
            </Button>
          </Group>
        </Alert>
      </Stack>
    );
  }

  if (!snapshot?.snapshot) {
    return (
      <Stack gap="sm">
        {title}
        <Paper withBorder p="xl" radius="md" ta="center">
          <Stack gap="sm" align="center">
            <Text fw={600}>Слепок не сформирован</Text>
            <Text size="sm" c="dimmed" maw={520}>
              Нет ни одного принятого слепка регистра захвата для окна планирования.
              Проверь загрузку выгрузок ФП (раздел «Загрузка плана»).
            </Text>
            <Button variant="light" leftSection={<IconRefresh size={14} />} onClick={() => void reload()}>
              Обновить
            </Button>
          </Stack>
        </Paper>
      </Stack>
    );
  }

  return (
    <Stack gap="sm">
      {title}
      <Paper withBorder p="xl" radius="md">
        <Text size="sm" c="dimmed">
          Снимок получен: {snapshot.facts.length} фактов · {snapshot.groups.length} групп · окно{" "}
          {snapshot.window[0]} … {snapshot.window[snapshot.window.length - 1]}. Таблицы витрины —
          следующая пачка окна (П.2).
        </Text>
      </Paper>
    </Stack>
  );
}
