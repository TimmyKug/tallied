# NixOS VM test: the module brings up PostgreSQL, migrations, web app, worker and MCP server,
# creates the declared notification channels once the account exists, signs in with a
# password (a proxy identity header signs nobody in), and gives the assistant a token with
# exactly the configured scopes.
# Run: nix build .#checks.x86_64-linux.module
flake:
{ pkgs, ... }:
{
  name = "tallied";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [ flake.nixosModules.default ];
      virtualisation.memorySize = 2048;
      # Root-only, like a real key: the admin wrapper must cope (it runs commands as `tallied`).
      environment.etc."tallied-key" = {
        text = "Wq2Xs0q1h3eA9XbVt8kC4hJm6pYfRz2uLnD5oG7iE1w=";
        mode = "0400";
      };
      environment.etc."ntfy-token" = {
        text = "tk_test_token";
        mode = "0400";
      };
      services.tallied = {
        enable = true;
        baseUrl = "https://money.example.org";
        cookieSecure = false;
        secretKeyFile = "/etc/tallied-key";
        notifications."my phone" = {
          user = "owner";
          url = "http://127.0.0.1:2586/money";
          tokenFile = "/etc/ntfy-token";
          priority = 4;
          events = [
            "transaction.salary"
            "bank.tan_required"
          ];
        };
        mcp = {
          publicUrl = "https://mcp.example.org";
          enable = true;
          user = "owner";
          scopes = [
            "read"
            "write:annotations"
          ];
        };
      };
      environment.systemPackages = [ pkgs.jq ];
    };

  testScript = ''
    machine.wait_for_unit("tallied.service")
    machine.wait_for_unit("tallied-worker.service")
    machine.wait_for_open_port(8000)

    # Nobody is signed in by a proxy identity header.
    machine.fail("curl -sf -H 'Tailscale-User-Login: owner' localhost:8000/api/auth/me")

    # Accounts are made with a password (the admin wrapper runs the CLI as the service user).
    machine.succeed(
        "TALLIED_NEW_PASSWORD=correct-horse-battery "
        "tallied-admin create-user owner --admin --name Owner"
    )
    machine.succeed("curl -sf localhost:8000/api/meta | jq -e '.signup_open == false'")
    machine.fail("curl -sf localhost:8000/api/auth/me")
    machine.succeed(
        "curl -sf -c /tmp/jar -H 'content-type: application/json' -H 'X-Tallied-Client: web' "
        "-d '{\"username\":\"owner\",\"password\":\"correct-horse-battery\"}' "
        "localhost:8000/api/auth/login"
    )
    me = "-b /tmp/jar"
    machine.succeed(f"curl -sf {me} localhost:8000/api/auth/me | jq -e '.is_admin == true and .name == \"Owner\"'")
    machine.succeed("curl -sf localhost:8000/ | grep -q '<div id=\"root\">'")

    # The declared channel is set up once its account exists.
    machine.succeed("systemctl restart tallied-setup")
    machine.wait_for_unit("tallied-setup.service")

    # The declared channel, with its token read from a root-only file.
    machine.succeed(
        f"curl -sf {me} localhost:8000/api/channels | jq -e "
        "'.[0].name == \"my phone\" and .[0].config.token == \"tk_test_token\" "
        "and .[0].config.priority == 4 and (.[0].events | length) == 2'"
    )
    # Restarting doesn't duplicate anything.
    machine.succeed("systemctl restart tallied-setup")
    machine.succeed(f"curl -sf {me} localhost:8000/api/channels | jq -e 'length == 1'")

    # The MCP server serves with a token that has exactly the configured scopes.
    machine.wait_for_unit("tallied-mcp.service")
    machine.wait_for_open_port(8765)
    token = machine.succeed("cat /var/lib/tallied/mcp/token").strip()
    machine.succeed(f"curl -sf -H 'Authorization: Bearer {token}' localhost:8000/api/accounts")
    status = machine.succeed(
        f"curl -s -o /dev/null -w '%{{http_code}}' -X POST -H 'Authorization: Bearer {token}' "
        "-H 'content-type: application/json' -d '{\"name\":\"x\",\"type\":\"asset\"}' "
        "localhost:8000/api/accounts"
    )
    assert status == "403", f"assistant token could create an account (HTTP {status})"
    machine.succeed("stat -c %a /var/lib/tallied/mcp/token | grep -qx 600")

    # The login for assistants: announced on its own address, which serves nothing else.
    public = "-H 'Host: mcp.example.org' localhost:8000"
    machine.succeed(
        f"curl -sf {public}/.well-known/oauth-authorization-server | jq -e "
        "'.issuer == \"https://mcp.example.org\" and "
        ".authorization_endpoint == \"https://money.example.org/oauth/authorize\"'"
    )
    machine.succeed(f"curl -s -o /dev/null -w '%{{http_code}}' -X POST {public}/mcp | grep -qx 401")
    machine.succeed(f"curl -s -o /dev/null -w '%{{http_code}}' {public}/ | grep -qx 404")

    # The admin wrapper runs CLI commands as the service user with the service environment.
    machine.succeed("tallied-admin create-token owner --name cli --scopes read")
  '';
}
