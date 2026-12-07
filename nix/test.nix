# NixOS VM test: the module brings up PostgreSQL, migrations, web app, worker and MCP server,
# and an assistant token with exactly the configured scopes. Run: nix build .#checks.x86_64-linux.module
flake:
{ pkgs, ... }:
{
  name = "tallied";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [ flake.nixosModules.default ];
      virtualisation.memorySize = 2048;
      environment.etc."tallied-key".text = "Wq2Xs0q1h3eA9XbVt8kC4hJm6pYfRz2uLnD5oG7iE1w=";
      services.tallied = {
        enable = true;
        baseUrl = "http://machine:8000";
        cookieSecure = false;
        secretKeyFile = "/etc/tallied-key";
        mcp = {
          enable = true;
          user = "owner@example.org";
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

    # Onboarding is open until the first account exists.
    machine.succeed("curl -sf localhost:8000/api/meta | jq -e '.signup_open == true'")
    machine.succeed(
        "curl -sf -c /tmp/jar -H 'content-type: application/json' "
        "-d '{\"email\":\"owner@example.org\",\"password\":\"correct horse battery\",\"name\":\"Owner\"}' "
        "localhost:8000/api/auth/signup"
    )
    machine.succeed("curl -sf localhost:8000/api/meta | jq -e '.signup_open == false'")
    machine.succeed("curl -sf localhost:8000/ | grep -q '<div id=\"root\">'")

    # The MCP server retries until the account exists, then serves with a scoped token.
    machine.succeed("systemctl restart tallied-mcp")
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

    # The admin wrapper runs CLI commands as the service user with the service environment.
    machine.succeed("tallied-admin create-token owner@example.org --name cli --scopes read")
  '';
}
