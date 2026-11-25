import { Alert, Badge, Button, Group, Loader, Paper, Stack, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconAlertCircle, IconRefresh } from "@tabler/icons-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  getReleasePlan,
  type ReleasePlanSnapshot,
} from "../api";
import { BalancePanel } from "../plan/BalancePanel";
import { CmpTable } from "../plan/CmpTable";
import type { ManualInputs } from "../plan/formulas";
import "../plan/screen.css";
import { computeVitrine, buildScreenModel, type ScreenModel } from "../plan/model";
import { currentMonthKey, dateShort, monthMeta } from "../plan/months";
import { OrdersTable } from "../plan/OrdersTable";
import { OutputTable } from "../plan/OutputTable";
import { PlanToolbar, basisSelectOptions } from "../plan/Toolbar";

const EMPTY_MANUAL: ManualInputs = { corrections: [], transfers: [] };

/** DEV-ONLY: мок слоя данных (фикстуры прототипа 023) — включается флагом
 *  localStorage «fp_mock_screen=1»; в прод-сборке ветка вырезается (import.meta.env.DEV). */
async function fetchSnapshot(params: { start?: string; horizon: number; basis_batch_id?: number }): Promise<ReleasePlanSnapshot> {
  if (import.meta.env.DEV && localStorage.getItem("fp_mock_screen") === "1") {
    const { mockReleasePlan } = await import("../plan/mock");
    return mockReleasePlan(params);
  }
  return getReleasePlan({ ...params, horizon: params.horizon });
}

/** Экран «План выпуска» (Э2-1, REQ-3): стр. 1 «Планирование» (заказы + выпуск +
 *  контроль балансов) и стр. 2 «Сравнение итогов». Данные — согласованный снимок
 *  операндов GET /planning/release-plan; формулы — клиент (REQ-4). */
export default function PlanOutputPage() {
  // ── параметры среза (тулбар) ──
  const [start, setStart] = useState<string | null>(null); // null = текущий месяц (ФД §6)
  const [horizon, setHorizon] = useState(4);
  const [basisId, setBasisId] = useState<number | null>(null); // null = последняя версия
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
  // Черновики (П.3) — пока пусты: таблицы показывают операнды снимка.
  const drafts = EMPTY_MANUAL;

  const reload = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchSnapshot({
        start: start ?? undefined,
        horizon,
        basis_batch_id: basisId ?? undefined,
      });
      setSnapshot(data);
      // Смена окна — производные состояния к дефолтам (выбор/замки/срез остатков).
      setSelectedOverride(null);
      setOstCutOverride(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [start, horizon, basisId]);

  useEffect(() => {
    void reload();
  }, [reload, reloadTick]);

  const months = snapshot?.window ?? [];
  const locks = useMemo(
    () => months.map((m) => lockOverrides[m] ?? (m <= currentMonthKey())),
    [months, lockOverrides],
  );
  const selected = useMemo(() => {
    if (selectedOverride) return selectedOverride;
    const open = months.map((_, i) => i).filter((i) => locks[i]);
    return open.length ? open.slice(0, 2) : months.length ? [0] : [];
  }, [selectedOverride, months, locks]);
  const ostCut = useMemo(() => {
    if (ostCutOverride != null) return ostCutOverride;
    let last = 0;
    months.forEach((_, i) => {
      if (!locks[i]) last = i;
    });
    return last;
  }, [ostCutOverride, months, locks]);

  const model: ScreenModel | null = useMemo(
    () => (snapshot ? buildScreenModel(snapshot) : null),
    [snapshot],
  );
  const vitrine = useMemo(
    () => (model ? computeVitrine(model, drafts, locks) : null),
    [model, drafts, locks],
  );

  const todayShort = snapshot?.snapshot ? dateShort(snapshot.snapshot.as_of).slice(0, 5) : "";
  const basisLabel = snapshot?.basis.selected ? `v${snapshot.basis.selected.load_batch_id}` : "—";
  const draftCount = 0;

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

  const header = (
    <div className="fp-pghead">
      <h1>План выпуска</h1>
      <Group gap="xs" wrap="wrap">
        {snapshot?.snapshot ? (
          <span className="fp-chip ok" data-tip="Момент фиксации слепка регистра захвата (все виды source_code)">
            <span className="dot" />
            слепок #{snapshot.snapshot.capture_id} от {dateShort(snapshot.snapshot.as_of)} {snapshot.snapshot.as_of.slice(11, 16)}
          </span>
        ) : (
          !loading && <span className="fp-chip">слепок: —</span>
        )}
        {snapshot?.basis.selected && (
          <span className="fp-chip" data-tip="Базис: оперативный план, последний у батча выгрузки (с выбором версии)">
            версия плана: {basisLabel}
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

  if (!snapshot?.snapshot || !model || !vitrine) {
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

  const basisOptions = basisSelectOptions(snapshot.basis.versions);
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
        <PlanToolbar
          tab={tab}
          onTabChange={setTab}
          start={start}
          onStartChange={setStart}
          horizon={horizon}
          onHorizonChange={setHorizon}
          basisId={effectiveBasisId}
          basisVersions={basisOptions}
          onBasisChange={setBasisId}
          months={months}
          selected={selected}
          onToggleMonth={toggleMonth}
          locks={locks}
          onToggleLock={toggleLock}
          draftCount={draftCount}
          onResetDrafts={() => toast("Черновиков нет — сбросывать нечего")}
          onSave={() => toast("Запись входов — следующая часть окна 024")}
          onExport={() => toast("Выгрузка Excel — следующая часть окна 024")}
          canEdit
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
                ostCut={ostCut}
                filters={filters}
                onFiltersChange={setFilters}
                basisLabel={basisLabel}
                snapshotId={snapshot.snapshot.capture_id}
                todayShort={todayShort}
              />
              <OutputTable
                model={model}
                vitrine={vitrine}
                selected={selected}
                locks={locks}
                ostCut={ostCut}
                onOstCutChange={setOstCutOverride}
                basisLabel={basisLabel}
              />
              <BalancePanel vitrine={vitrine} />
            </>
          ) : (
            <CmpTable
              model={model}
              vitrine={vitrine}
              selected={selected}
              manual={drafts}
              todayShort={todayShort}
            />
          )}
        </div>
        {/* фильтры строк подключаются вместе с вводом (П.3): демо-панель прототипа
            в продукт не входит (чек-лист I.16) */}
        <Badge variant="light" color="gray" style={{ alignSelf: "flex-start" }}>
          экран в разработке: ввод черновиков, запись входов и экспорт Excel — следующие части окна 024
        </Badge>
      </Stack>
    </div>
  );
}
