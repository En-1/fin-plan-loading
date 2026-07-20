import {
  Button,
  Center,
  Paper,
  PasswordInput,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { login } from "../api";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  // Куда вернуть пользователя после входа (если его сюда перекинуло с защищённой страницы).
  const from = (location.state as { from?: { pathname: string } })?.from?.pathname ?? "/";

  async function handleLogin() {
    if (!email || !password) {
      notifications.show({ color: "orange", message: "Введите email и пароль" });
      return;
    }
    setLoading(true);
    try {
      await login(email, password);
      navigate(from, { replace: true });
    } catch (e) {
      notifications.show({
        color: "red",
        title: "Ошибка входа",
        message: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setLoading(false);
    }
  }

  function onKey(e: React.KeyboardEvent) {
    if (e.key === "Enter") void handleLogin();
  }

  return (
    <Center h="100vh" bg="gray.0">
      <Paper shadow="sm" p="xl" radius="md" w={380}>
        <Stack gap="md">
          <div>
            <Title order={3} fw={700}>
              Финансовый план
            </Title>
            <Text size="sm" c="dimmed">
              Войдите через аккаунт платформы Каратова
            </Text>
          </div>
          <TextInput
            label="Электронная почта"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.currentTarget.value)}
            onKeyDown={onKey}
            autoFocus
            autoComplete="email"
          />
          <PasswordInput
            label="Пароль"
            value={password}
            onChange={(e) => setPassword(e.currentTarget.value)}
            onKeyDown={onKey}
            autoComplete="current-password"
          />
          <Button onClick={() => void handleLogin()} loading={loading} fullWidth mt="xs">
            Войти
          </Button>
        </Stack>
      </Paper>
    </Center>
  );
}
