import { AppShell, Burger, Button, Group, NavLink, Text, Title } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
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

/** Единый реестр разделов: и меню, и маршруты строятся отсюда — нельзя добавить
 *  страницу в навигацию и забыть маршрут (или наоборот). */
const NAV: { path: string; label: string; element: RouteObject["element"] }[] = [
  { path: "/dicts", label: "Справочники", element: <DictsPage /> },
  { path: "/plan-load", label: "Загрузка плана", element: <PlanLoadPage /> },
  { path: "/plans", label: "Загруженные планы", element: <PlansPage /> },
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

  return (
    <AppShell
      header={{ height: 56 }}
      navbar={{ width: 240, breakpoint: "sm", collapsed: { mobile: !opened } }}
      padding="md"
    >
      <AppShell.Header px="md">
        <Group h="100%" justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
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

      <AppShell.Navbar p="sm">
        {NAV.map((item) => (
          <NavLink
            key={item.path}
            component={Link}
            to={item.path}
            label={item.label}
            active={location.pathname.startsWith(item.path)}
          />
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
