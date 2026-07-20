import {
  ActionIcon,
  Badge,
  Button,
  Checkbox,
  Group,
  Loader,
  Modal,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconPencil, IconPlus, IconSearch, IconTrash } from "@tabler/icons-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  createDictItem,
  deleteDictItem,
  getDictMeta,
  listDict,
  updateDictItem,
  type DictField,
  type DictMeta,
  type DictRow,
} from "../api";

const PAGE_SIZE = 100;

/** Пустая форма справочника: булевы поля по умолчанию включены. */
function emptyForm(meta: DictMeta): Record<string, unknown> {
  const form: Record<string, unknown> = {};
  for (const f of meta.fields) {
    if (f.type === "boolean") form[f.key] = true;
    else if (f.type === "select") form[f.key] = f.options[0]?.value ?? "";
    else form[f.key] = "";
  }
  return form;
}

function rowToForm(meta: DictMeta, row: DictRow): Record<string, unknown> {
  const form: Record<string, unknown> = {};
  for (const f of meta.fields) {
    const v = row[f.key];
    form[f.key] = f.type === "boolean" ? Boolean(v) : (v ?? "");
  }
  return form;
}

/** Одно поле формы, отрисованное по описанию из /dictionaries/meta. */
function FieldInput({
  field,
  value,
  onChange,
}: {
  field: DictField;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  if (field.type === "boolean") {
    return (
      <Checkbox
        label={field.label_ru}
        description={field.help || undefined}
        checked={Boolean(value)}
        onChange={(e) => onChange(e.currentTarget.checked)}
      />
    );
  }
  if (field.type === "select") {
    return (
      <Select
        label={field.label_ru}
        description={field.help || undefined}
        withAsterisk={field.required}
        data={field.options.map((o) => ({ value: o.value, label: o.label }))}
        value={String(value ?? "")}
        onChange={(v) => onChange(v ?? "")}
        allowDeselect={false}
      />
    );
  }
  return (
    <TextInput
      label={field.label_ru}
      description={field.help || undefined}
      withAsterisk={field.required}
      type={field.type === "number" ? "number" : "text"}
      value={String(value ?? "")}
      onChange={(e) => onChange(e.currentTarget.value)}
    />
  );
}

/** Таблица одного справочника + создание/редактирование/удаление. */
function DictTable({ meta }: { meta: DictMeta }) {
  const [rows, setRows] = useState<DictRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");

  const [modalOpened, modal] = useDisclosure(false);
  const [editing, setEditing] = useState<DictRow | null>(null);
  const [form, setForm] = useState<Record<string, unknown>>(() => emptyForm(meta));
  const [saving, setSaving] = useState(false);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listDict(meta.name, { q: search, limit: PAGE_SIZE });
      setRows(page.items);
      setTotal(page.total);
    } catch (e) {
      notifications.show({
        color: "red",
        title: "Не удалось загрузить справочник",
        message: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setLoading(false);
    }
  }, [meta.name, search]);

  useEffect(() => {
    void reload();
  }, [reload]);

  // Поиск с задержкой — не дёргаем API на каждое нажатие клавиши.
  useEffect(() => {
    const t = setTimeout(() => setSearch(query.trim()), 300);
    return () => clearTimeout(t);
  }, [query]);

  function openCreate() {
    setEditing(null);
    setForm(emptyForm(meta));
    modal.open();
  }

  function openEdit(row: DictRow) {
    setEditing(row);
    setForm(rowToForm(meta, row));
    modal.open();
  }

  async function save() {
    setSaving(true);
    try {
      if (editing) await updateDictItem(meta.name, editing.id, form);
      else await createDictItem(meta.name, form);
      notifications.show({ color: "green", message: editing ? "Изменено" : "Добавлено" });
      modal.close();
      await reload();
    } catch (e) {
      notifications.show({
        color: "red",
        title: "Не удалось сохранить",
        message: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setSaving(false);
    }
  }

  async function remove(row: DictRow) {
    const code = String(row.code ?? row.id);
    if (!window.confirm(`Удалить запись «${code}»?`)) return;
    try {
      await deleteDictItem(meta.name, row.id);
      notifications.show({ color: "green", message: "Удалено" });
      await reload();
    } catch (e) {
      notifications.show({
        color: "red",
        title: "Не удалось удалить",
        message: e instanceof Error ? e.message : String(e),
      });
    }
  }

  function renderCell(field: DictField, row: DictRow) {
    const v = row[field.key];
    if (field.type === "boolean") {
      return v ? (
        <Badge color="green" variant="light">Да</Badge>
      ) : (
        <Badge color="gray" variant="light">Нет</Badge>
      );
    }
    if (field.type === "select") {
      return field.options.find((o) => o.value === v)?.label ?? String(v ?? "");
    }
    return String(v ?? "—");
  }

  return (
    <Stack gap="sm">
      <Text size="sm" c="dimmed">{meta.help}</Text>

      <Group justify="space-between">
        <TextInput
          placeholder="Поиск по коду и наименованию"
          leftSection={<IconSearch size={16} />}
          value={query}
          onChange={(e) => setQuery(e.currentTarget.value)}
          w={320}
        />
        <Group gap="sm">
          <Text size="sm" c="dimmed">
            Всего: {total}
            {total > PAGE_SIZE ? ` (показаны первые ${PAGE_SIZE})` : ""}
          </Text>
          <Button leftSection={<IconPlus size={16} />} onClick={openCreate}>
            Добавить
          </Button>
        </Group>
      </Group>

      {loading ? (
        <Group justify="center" p="xl"><Loader /></Group>
      ) : rows.length === 0 ? (
        <Text c="dimmed" ta="center" p="xl">
          {search ? "Ничего не найдено" : "Справочник пуст — добавьте первую запись"}
        </Text>
      ) : (
        <Table striped highlightOnHover withTableBorder>
          <Table.Thead>
            <Table.Tr>
              {meta.fields.map((f) => (
                <Table.Th key={f.key}>{f.label_ru}</Table.Th>
              ))}
              <Table.Th w={100} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((row) => (
              <Table.Tr key={row.id}>
                {meta.fields.map((f) => (
                  <Table.Td key={f.key}>{renderCell(f, row)}</Table.Td>
                ))}
                <Table.Td>
                  <Group gap={4} justify="flex-end" wrap="nowrap">
                    <Tooltip label="Изменить" withArrow>
                      <ActionIcon variant="subtle" onClick={() => openEdit(row)}>
                        <IconPencil size={16} />
                      </ActionIcon>
                    </Tooltip>
                    <Tooltip label="Удалить" withArrow>
                      <ActionIcon variant="subtle" color="red" onClick={() => void remove(row)}>
                        <IconTrash size={16} />
                      </ActionIcon>
                    </Tooltip>
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      <Modal
        opened={modalOpened}
        onClose={modal.close}
        title={editing ? `Изменить: ${meta.title_ru}` : `Добавить: ${meta.title_ru}`}
      >
        <Stack gap="md">
          {meta.fields.map((f) => (
            <FieldInput
              key={f.key}
              field={f}
              value={form[f.key]}
              onChange={(v) => setForm((prev) => ({ ...prev, [f.key]: v }))}
            />
          ))}
          <Group justify="flex-end" mt="sm">
            <Button variant="default" onClick={modal.close}>Отмена</Button>
            <Button onClick={() => void save()} loading={saving}>Сохранить</Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}

export default function DictsPage() {
  const [meta, setMeta] = useState<DictMeta[] | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getDictMeta()
      .then((m) => {
        setMeta(m);
        setActive(m[0]?.name ?? null);
      })
      .catch((e: unknown) =>
        setError(e instanceof Error ? e.message : String(e)),
      );
  }, []);

  const activeMeta = useMemo(
    () => meta?.find((m) => m.name === active) ?? null,
    [meta, active],
  );

  if (error) return <Text c="red">Не удалось загрузить справочники: {error}</Text>;
  if (!meta) return <Group justify="center" p="xl"><Loader /></Group>;

  return (
    <Stack gap="md">
      <Title order={3}>Справочники</Title>
      <Tabs value={active} onChange={setActive} keepMounted={false}>
        <Tabs.List>
          {meta.map((m) => (
            <Tabs.Tab key={m.name} value={m.name}>
              {m.title_ru}
            </Tabs.Tab>
          ))}
        </Tabs.List>
      </Tabs>
      {activeMeta && <DictTable key={activeMeta.name} meta={activeMeta} />}
    </Stack>
  );
}
