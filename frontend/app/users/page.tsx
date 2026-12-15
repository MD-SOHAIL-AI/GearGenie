"use client";
import Page from "@/components/Page";
import { useCallback, useEffect, useState } from "react";
import Confirm from "@/components/Confirm";
import Icon from "@/components/Icons";
import { useUser } from "@/components/Shell";
import { api, User } from "@/lib/api";

export default function Users() {
  const me = useUser();
  const [users, setUsers] = useState<User[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api<User[]>("/users").then(setUsers).catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function run(action: () => Promise<unknown>) {
    setError("");
    try {
      await action();
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  function add(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const element = e.currentTarget;
    run(async () => { await api("/users", { body: Object.fromEntries(new FormData(element)) }); element.reset(); });
  }

  return (
    <Page>
      <div className="page-head">
        <h1>Users</h1>
        <p>Technicians ask questions and record fixes. Supervisors also review fixes and see quality. Admins manage everything.</p>
      </div>
      {error && <p className="notice bad" role="alert"><Icon name="warning" />{error}</p>}
      <form className="panel stack" onSubmit={add}>
        <h2>Add a person</h2>
        <div className="grid2">
          <label>Username<input id="new-username" name="username" required minLength={3} maxLength={40} autoComplete="off" autoCapitalize="none" /></label>
          <label>Full name<input id="new-name" name="name" maxLength={120} /></label>
          <label>Password (8+ characters)<input id="new-password" name="password" type="password" required minLength={8} autoComplete="new-password" /></label>
          <label>Role<select id="new-role" name="role"><option>technician</option><option>supervisor</option><option>admin</option></select></label>
        </div>
        <button className="primary"><Icon name="plus" />Add user</button>
      </form>
      <div className="panel scroll">
        <table>
          <thead><tr><th>Name</th><th>Username</th><th>Role</th><th></th></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <td>{u.name}{u.id === me.id && <span className="tag" style={{ marginLeft: 8 }}>you</span>}</td><td>{u.username}</td><td>{u.role}</td>
                <td>{u.id !== me.id && <Confirm label="Delete" onConfirm={() => run(() => api(`/users/${u.id}`, { method: "DELETE" }))} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Page>
  );
}
