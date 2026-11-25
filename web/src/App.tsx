import {
  ActionIcon,
  AppShell,
  Burger,
  Button,
  Group,
  NavLink,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure, useLocalStorage } from "@mantine/hooks";
import {
  IconBook,
  IconChartHistogram,
  IconFileSpreadsheet,
  IconLayoutSidebar,
  IconUpload,
} from "@tabler/icons-react";
import type { ReactNode } from "react";
import {
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  type RouteObject,
} from "react-router-dom";

import { getEmailFromToken, getToken, logout } from "./api";
import DictsPage from "./pages/DictsPage";
import LoginPage from "./pages/LoginPage";
import PlanLoadPage from "./pages/PlanLoadPage";
import PlansPage from "./pages/PlansPage";
import PlanOutputPage from "./pages/PlanOutputPage";

/** Иконка раздела меню — в rail видна только она (подпись — в тултипе). */
const NAV_ICONS: Record<string, ReactNode> = {
  "/dicts": <IconBook size={18} stroke={1.6} />,
  "/plan-load": <IconUpload size={18} stroke={1.6} />,
  "/plans": <IconFileSpreadsheet size={18} stroke={1.6} />,
  "/plan-output": <IconChartHistogram size={18} stroke={1.6} />,
};

/** Единый реестр разделов: и меню, и маршруты строятся отсюда — нельзя добавить
 *  страницу в навигацию и забыть маршрут (или наоборот). */
const NAV: { path: string; label: string; element: RouteObject["element"] }[] = [
  { path: "/dicts", label: "Справочники", element: <DictsPage /> },
  { path: "/plan-load", label: "Загрузка плана", element: <PlanLoadPage /> },
  { path: "/plans", label: "Загруженные планы", element: <PlansPage /> },
  { path: "/plan-output", label: "План выпуска", element: <PlanOutputPage /> },
];

function RequireAuth({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  if (!getToken()) {
    // Запоминаем, куда пользователь шёл, чтобы вернуть его туда после входа.
    return <Navigate to="/login" state={{ from: location }} replace />;
  }
  return <>{children}</>;
}

function Shell() {
  const location = useLocation();
  const [opened, { toggle }] = useDisclosure();
  const email = getEmailFromToken();
  // Rail (меню до иконок, 56px) — освобождает ширину таблицам «Плана выпуска»
  // (спека 023 §3.1). Состояние живёт между сессиями: localStorage.
  const [rail, setRail] = useLocalStorage<boolean>({
    key: "fin_plan_navbar_rail",
    defaultValue: false,
  });
  const toggleRail = () => setRail((v) => !v);

  return (
    <AppShell
      header={{ height: 56 }}
      navbar={{
        width: rail ? 56 : 240,
        breakpoint: "sm",
        collapsed: { mobile: !opened },
      }}
      padding="md"
    >
      <AppShell.Header px="md">
        <Group h="100%" justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
            <Tooltip
              label={rail ? "Развернуть меню" : "Свернуть меню до иконок"}
              position="bottom"
              withArrow
            >
              <ActionIcon
                variant="default"
                onClick={toggleRail}
                aria-label={rail ? "Развернуть меню" : "Свернуть меню до иконок"}
                aria-pressed={rail}
                visibleFrom="sm"
                size="sm"
              >
                <IconLayoutSidebar size={15} stroke={1.8} aria-hidden />
              </ActionIcon>
            </Tooltip>
            <Title order={4} fw={700}>
              Финансовый план
            </Title>
          </Group>
          <Group gap="sm" wrap="nowrap">
            {email && (
              <Text size="sm" c="dimmed" visibleFrom="xs">
                {email}
              </Text>
            )}
            <Button size="xs" variant="subtle" color="gray" onClick={() => void logout()}>
              Выйти
            </Button>
          </Group>
        </Group>
      </AppShell.Header>

      <AppShell.Navbar p={rail ? "xs" : "sm"}>
        {NAV.map((item) => (
          <Tooltip key={item.path} label={item.label} position="right" disabled={!rail} withArrow>
            <NavLink
              component={Link}
              to={item.path}
              label={rail ? undefined : item.label}
              leftSection={NAV_ICONS[item.path] ?? null}
              active={location.pathname.startsWith(item.path)}
              styles={{
                root: {
                  justifyContent: rail ? "center" : undefined,
                  paddingRight: rail ? 0 : undefined,
                },
              }}
            />
          </Tooltip>
        ))}
      </AppShell.Navbar>

      <AppShell.Main>
        <Routes>
          {NAV.map((item) => (
            <Route key={item.path} path={item.path} element={item.element} />
          ))}
          {/* Корень ведёт в первый раздел; неизвестные пути — туда же. */}
          <Route path="/" element={<Navigate to={NAV[0].path} replace />} />
          <Route path="*" element={<Navigate to={NAV[0].path} replace />} />
        </Routes>
      </AppShell.Main>
    </AppShell>
  );
}

export default function App() {
  return (
    <Routes>
      {/* Логин — вне оболочки: на странице входа не должно быть меню и кнопки «Выйти». */}
      <Route path="/login" element={<LoginPage />} />
      <Route
        path="*"
        element={
          <RequireAuth>
            <Shell />
          </RequireAuth>
        }
      />
    </Routes>
  );
}
