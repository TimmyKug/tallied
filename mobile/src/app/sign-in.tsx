import { ArrowRight, Server } from "lucide-react-native";
import { useEffect, useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { LogoMark, TallyBackdrop } from "@/components/Logo";
import { Button, Card, ErrorNote, Field, Input, T } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";

export default function SignIn() {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  const auth = useAuth();
  const [step, setStep] = useState<"server" | "login">("server");
  const [server, setServer] = useState(auth.server || (Platform.OS === "web" ? globalThis.location?.origin ?? "" : ""));
  const [signup, setSignup] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  // Coming back after sign-out: the server is known, go straight to the login.
  useEffect(() => {
    if (auth.server) checkServer(auth.server);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function checkServer(s = server) {
    setBusy(true);
    setError(null);
    try {
      const r = await auth.probe(s);
      setServer(r.server);
      setSignup(r.signupOpen);
      setStep("login");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      if (signup) await auth.signUp(server, username, password, name);
      else await auth.signIn(server, username, password);
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <TallyBackdrop />
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : undefined} style={{ flex: 1 }}>
        <ScrollView
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ flexGrow: 1, justifyContent: "center", padding: 20, paddingTop: insets.top + 24, paddingBottom: insets.bottom + 24 }}
        >
          <View style={{ alignItems: "center", marginBottom: 28 }}>
            <LogoMark size={60} />
            <T v="hero" style={{ marginTop: 18, fontSize: 52 }}>
              {signup && step === "login" ? "Welcome." : "Tallied"}
            </T>
            <T tone="muted" center style={{ marginTop: 6 }}>
              {step === "server"
                ? "Your finances, tallied. Connect to your own server."
                : signup
                  ? "Create your account. It stays on your server."
                  : "Sign in to your server."}
            </T>
          </View>

          <Card style={{ padding: 20, maxWidth: 440, width: "100%", alignSelf: "center" }}>
            {step === "server" ? (
              <>
                <Field label="Server address" hint="Where your Tallied runs, e.g. money.example.org or 192.168.1.10:8000.">
                  <Input
                    value={server}
                    onChangeText={setServer}
                    placeholder="https://money.example.org"
                    autoCapitalize="none"
                    autoCorrect={false}
                    keyboardType="url"
                    textContentType="URL"
                    returnKeyType="next"
                    onSubmitEditing={() => checkServer()}
                    autoFocus={!server}
                  />
                </Field>
                <ErrorNote error={error} />
                <Button title="Continue" variant="primary" size="lg" icon={ArrowRight} loading={busy} onPress={() => checkServer()} />
              </>
            ) : (
              <>
                <Button
                  title={server.replace(/^https?:\/\//, "")}
                  variant="ghost"
                  size="sm"
                  icon={Server}
                  onPress={() => setStep("server")}
                  style={{ alignSelf: "flex-start", marginBottom: 10, marginLeft: -8 }}
                />
                {signup && (
                  <Field label="Your name">
                    <Input value={name} onChangeText={setName} placeholder="Optional" autoComplete="name" textContentType="name" />
                  </Field>
                )}
                <Field label="Username">
                  <Input
                    value={username}
                    onChangeText={setUsername}
                    autoCapitalize="none"
                    autoCorrect={false}
                    autoComplete="username"
                    textContentType="username"
                    returnKeyType="next"
                    autoFocus
                  />
                </Field>
                <Field label="Password" hint={signup ? "At least 10 characters." : undefined}>
                  <Input
                    value={password}
                    onChangeText={setPassword}
                    secureTextEntry
                    autoComplete={signup ? "new-password" : "current-password"}
                    textContentType={signup ? "newPassword" : "password"}
                    returnKeyType="go"
                    onSubmitEditing={submit}
                  />
                </Field>
                <ErrorNote error={error} />
                <Button title={signup ? "Create account" : "Sign in"} variant="primary" size="lg" loading={busy} disabled={!username || !password} onPress={submit} />
              </>
            )}
          </Card>
          <T v="caption" tone="faint" center style={{ marginTop: 20 }}>
            Read-only bank access. Your data stays on your server.
          </T>
        </ScrollView>
      </KeyboardAvoidingView>
    </View>
  );
}
