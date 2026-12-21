import { Eye, EyeOff } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

type AccessProps = {
  busy: boolean;
  error: string;
  onSubmit: (path: "/login" | "/register", credentials: object) => void;
  clearError: () => void;
};

export function Access({ busy, error, onSubmit, clearError }: AccessProps) {
  const [register, setRegister] = useState(false);
  const [canRegister, setCanRegister] = useState(false);
  useEffect(() => {
    api<{ registration: boolean }>("/access").then(({ registration }) => {
      setCanRegister(registration);
      setRegister(registration);
    }).catch(() => setCanRegister(false));
  }, []);
  const [visible, setVisible] = useState(false);

  function switchForm() {
    clearError();
    setVisible(false);
    setRegister(!register);
  }

  return (
    <main className="access">
      <header className="topbar">
        <span className="wordmark">Polaris</span>
        {canRegister && <div className="switch-form">
          <span>{register ? "Already registered?" : "New to Polaris?"}</span>
          <Button variant="outline" onClick={switchForm} disabled={busy}>
            {register ? "Sign in" : "Create account"}
          </Button>
        </div>}
      </header>

      <form
        key={register ? "register" : "login"}
        className="account"
        onSubmit={event => {
          event.preventDefault();
          const credentials = Object.fromEntries(new FormData(event.currentTarget));
          onSubmit(register ? "/register" : "/login", credentials);
        }}
      >
        <h1>{register ? "Create your account" : "Sign in to Polaris"}</h1>
        <p>{register ? "Save your PDFs and return to your questions anytime." : "Pick up where you left off."}</p>
        <label>
          Username
          <Input
            name="username"
            required
            minLength={3}
            maxLength={40}
            pattern="[a-zA-Z0-9_.\-]+"
            title="Use letters, numbers, dots, hyphens or underscores."
            autoComplete="username"
          />
        </label>
        <div className="password">
          <label htmlFor="password">Password</label>
          <Input className="pr-12"
            id="password"
            name="password"
            type={visible ? "text" : "password"}
            required
            minLength={10}
            maxLength={128}
            autoComplete={register ? "new-password" : "current-password"}
          />
          <Button
            size="icon" variant="ghost" aria-controls="password"
            aria-label={visible ? "Hide password" : "Show password"}
            title={visible ? "Hide password" : "Show password"}
            onClick={() => setVisible(!visible)}
          >
            {visible ? <EyeOff aria-hidden /> : <Eye aria-hidden />}
          </Button>
        </div>
        {register && <small>Use at least 10 characters.</small>}
        {error && <p role="alert">{error}</p>}
        <Button type="submit" disabled={busy}>
          {register ? "Create account" : "Sign in"}
        </Button>
      </form>
    </main>
  );
}
