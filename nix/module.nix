# NixOS module: services.tallied runs the web app, the background worker, an optional MCP
# server for AI assistants, and (by default) a local PostgreSQL database.
#
# Minimal use:
#
#   services.tallied = {
#     enable = true;
#     baseUrl = "https://money.example.org";
#     secretKeyFile = "/run/secrets/tallied-key";    # `tallied gen-key`
#     fintsProductIdFile = "/run/secrets/fints-id";  # optional, enables bank sync
#   };
flake:
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.tallied;
  inherit (lib)
    mkOption
    mkEnableOption
    mkIf
    types
    optionalAttrs
    ;

  localDb = cfg.database.createLocally;
  databaseUrl =
    if localDb then "postgresql+psycopg://tallied@/tallied?host=/run/postgresql" else cfg.database.url;

  environment = {
    TALLIED_DATABASE_URL = databaseUrl;
    TALLIED_BASE_URL = cfg.baseUrl;
    TALLIED_ALLOW_SIGNUP = lib.boolToString cfg.allowSignup;
    TALLIED_COOKIE_SECURE = lib.boolToString cfg.cookieSecure;
    PYTHONUNBUFFERED = "1";
  }
  // optionalAttrs (cfg.trustedUserHeader != null) {
    TALLIED_TRUSTED_USER_HEADER = cfg.trustedUserHeader;
  }
  // optionalAttrs (cfg.secretKeyFile != null) {
    TALLIED_SECRET_KEY_FILE = "%d/secret_key";
  }
  // optionalAttrs (cfg.fintsProductIdFile != null) {
    TALLIED_FINTS_PRODUCT_ID_FILE = "%d/fints_product_id";
  }
  // optionalAttrs (cfg.database.passwordFile != null) {
    PGPASSFILE = "%d/pgpass";
  }
  // cfg.environment;

  credentials =
    lib.optional (cfg.secretKeyFile != null) "secret_key:${cfg.secretKeyFile}"
    ++ lib.optional (cfg.fintsProductIdFile != null) "fints_product_id:${cfg.fintsProductIdFile}"
    ++ lib.optional (cfg.database.passwordFile != null) "pgpass:${cfg.database.passwordFile}";

  hardening = {
    User = "tallied";
    Group = "tallied";
    StateDirectory = "tallied";
    WorkingDirectory = "/var/lib/tallied";
    LoadCredential = credentials;
    NoNewPrivileges = true;
    PrivateTmp = true;
    PrivateDevices = true;
    ProtectSystem = "strict";
    ProtectHome = true;
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectKernelLogs = true;
    ProtectControlGroups = true;
    ProtectClock = true;
    ProtectHostname = true;
    RestrictNamespaces = true;
    RestrictRealtime = true;
    RestrictSUIDSGID = true;
    LockPersonality = true;
    SystemCallArchitectures = "native";
    SystemCallFilter = [ "@system-service" ];
    CapabilityBoundingSet = "";
    RestrictAddressFamilies = [
      "AF_UNIX"
      "AF_INET"
      "AF_INET6"
    ];
    UMask = "0077";
  };

  dbUnits = lib.optional localDb "postgresql.service";
  tallied = lib.getExe cfg.package;
in
{
  options.services.tallied = {
    enable = mkEnableOption "Tallied, a self-hosted personal finance app";

    package = mkOption {
      type = types.package;
      default = flake.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalExpression "tallied.packages.\${system}.default";
      description = "The Tallied package (backend with the bundled frontend).";
    };

    host = mkOption {
      type = types.str;
      default = "127.0.0.1";
      description = "Address the web app listens on. Put a reverse proxy in front for HTTPS.";
    };

    port = mkOption {
      type = types.port;
      default = 8000;
      description = "Port of the web app.";
    };

    baseUrl = mkOption {
      type = types.str;
      example = "https://money.example.org";
      description = "Public URL of the web app, used in notification links.";
    };

    cookieSecure = mkOption {
      type = types.bool;
      default = true;
      description = "Send session cookies only over HTTPS. Disable only for plain-HTTP setups.";
    };

    allowSignup = mkOption {
      type = types.bool;
      default = true;
      description = ''
        Allow creating the first account in the browser. Only the very first account can sign
        up this way; further users need `tallied create-user`.
      '';
    };

    trustedUserHeader = mkOption {
      type = types.nullOr types.str;
      default = null;
      example = "Tailscale-User-Login";
      description = ''
        Header set by a trusted reverse proxy that carries the signed-in user's email (for
        example `tailscale serve`). Only set this if the app is reachable exclusively through
        that proxy; anyone who can reach the port directly could forge it.
      '';
    };

    secretKeyFile = mkOption {
      type = types.nullOr types.path;
      default = null;
      description = ''
        File with the key that encrypts bank PINs at rest (`tallied gen-key`). Required for
        bank connections. Keep it out of the Nix store (agenix, sops-nix, ...).
      '';
    };

    fintsProductIdFile = mkOption {
      type = types.nullOr types.path;
      default = null;
      description = ''
        File with your FinTS product registration number. Without it, bank sync via FinTS is
        disabled; file imports still work. See docs/fints.md.
      '';
    };

    database = {
      createLocally = mkOption {
        type = types.bool;
        default = true;
        description = "Create a local PostgreSQL database `tallied`, owned by the `tallied` user.";
      };
      url = mkOption {
        type = types.str;
        default = "";
        example = "postgresql+psycopg://tallied@db.internal/tallied";
        description = "SQLAlchemy URL of an external database (when createLocally is off).";
      };
      passwordFile = mkOption {
        type = types.nullOr types.path;
        default = null;
        description = "A libpq .pgpass file for an external database.";
      };
    };

    environment = mkOption {
      type = types.attrsOf types.str;
      default = { };
      example = {
        TALLIED_FINTS_SYNC_INTERVAL_MINUTES = "240";
      };
      description = "Extra environment variables for all Tallied services.";
    };

    mcp = {
      enable = mkEnableOption "the MCP server (streamable HTTP) for AI assistants";
      host = mkOption {
        type = types.str;
        default = "127.0.0.1";
        description = "Address the MCP server listens on.";
      };
      port = mkOption {
        type = types.port;
        default = 8765;
        description = "Port of the MCP server.";
      };
      tokenName = mkOption {
        type = types.str;
        default = "mcp";
        description = "Name of the API token created for the MCP server.";
      };
      user = mkOption {
        type = types.str;
        example = "me@example.org";
        description = "Email of the Tallied account the MCP server acts for.";
      };
      scopes = mkOption {
        type = types.listOf (
          types.enum [
            "read"
            "write:annotations"
            "write:rules"
            "write:subscriptions"
            "write:transactions"
          ]
        );
        default = [
          "read"
          "write:annotations"
        ];
        description = ''
          What the assistant may do. `read` sees everything; `write:annotations` sets
          categories, tags and notes; `write:rules` creates rules; `write:subscriptions` changes
          subscription status. No scope can move money: Tallied has no payment code at all.
        '';
      };
    };
  };

  config = mkIf cfg.enable {
    assertions = [
      {
        assertion = localDb || cfg.database.url != "";
        message = "services.tallied: set database.url or enable database.createLocally.";
      }
    ];

    users.users.tallied = {
      isSystemUser = true;
      group = "tallied";
      home = "/var/lib/tallied";
    };
    users.groups.tallied = { };

    services.postgresql = mkIf localDb {
      enable = true;
      ensureDatabases = [ "tallied" ];
      ensureUsers = [
        {
          name = "tallied";
          ensureDBOwnership = true;
        }
      ];
    };

    environment.systemPackages = [
      # `sudo -u tallied tallied create-user ...` with the right environment.
      (pkgs.writeShellScriptBin "tallied-admin" ''
        set -a
        ${lib.concatStringsSep "\n" (
          lib.mapAttrsToList (k: v: "${k}=${lib.escapeShellArg (lib.replaceStrings [ "%d/" ] [ "" ] v)}") (
            removeAttrs environment [
              "TALLIED_SECRET_KEY_FILE"
              "TALLIED_FINTS_PRODUCT_ID_FILE"
              "PGPASSFILE"
            ]
          )
        )}
        ${lib.optionalString (cfg.secretKeyFile != null) "TALLIED_SECRET_KEY_FILE=${cfg.secretKeyFile}"}
        ${lib.optionalString (
          cfg.fintsProductIdFile != null
        ) "TALLIED_FINTS_PRODUCT_ID_FILE=${cfg.fintsProductIdFile}"}
        ${lib.optionalString (cfg.database.passwordFile != null) "PGPASSFILE=${cfg.database.passwordFile}"}
        set +a
        cd /var/lib/tallied
        exec ${pkgs.util-linux}/bin/runuser -u tallied -- ${tallied} "$@"
      '')
    ];

    systemd.services.tallied-migrate = {
      description = "Tallied database migrations";
      after = dbUnits ++ [ "postgresql-setup.service" ];
      requires = dbUnits;
      wantedBy = [ "multi-user.target" ];
      inherit environment;
      serviceConfig = hardening // {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${tallied} migrate";
      };
    };

    systemd.services.tallied = {
      description = "Tallied web app";
      after = [
        "network.target"
        "tallied-migrate.service"
      ];
      requires = [ "tallied-migrate.service" ];
      wantedBy = [ "multi-user.target" ];
      inherit environment;
      serviceConfig = hardening // {
        ExecStart = "${tallied} serve --host ${cfg.host} --port ${toString cfg.port}";
        Restart = "on-failure";
        RestartSec = 5;
      };
    };

    systemd.services.tallied-worker = {
      description = "Tallied background worker (bank sync, rules, notifications)";
      after = [
        "network-online.target"
        "tallied-migrate.service"
      ];
      wants = [ "network-online.target" ];
      requires = [ "tallied-migrate.service" ];
      wantedBy = [ "multi-user.target" ];
      inherit environment;
      serviceConfig = hardening // {
        ExecStart = "${tallied} worker";
        Restart = "always";
        RestartSec = 10;
      };
    };

    systemd.services.tallied-mcp = mkIf cfg.mcp.enable {
      description = "Tallied MCP server for AI assistants";
      after = [ "tallied.service" ];
      requires = [ "tallied-migrate.service" ];
      wantedBy = [ "multi-user.target" ];
      environment = environment // {
        TALLIED_URL = "http://${if cfg.host == "0.0.0.0" then "127.0.0.1" else cfg.host}:${toString cfg.port}";
        TALLIED_TOKEN_FILE = "/var/lib/tallied/mcp/token";
      };
      serviceConfig = hardening // {
        # Create (or rotate to the configured scopes) the assistant's token, then serve.
        ExecStartPre = "${pkgs.writeShellScript "tallied-mcp-token" ''
          set -eu
          mkdir -p /var/lib/tallied/mcp
          ${tallied} create-token ${lib.escapeShellArg cfg.mcp.user} \
            --name ${lib.escapeShellArg cfg.mcp.tokenName} \
            --scopes ${lib.concatStringsSep "," cfg.mcp.scopes} \
            --output /var/lib/tallied/mcp/token --replace
        ''}";
        ExecStart = "${tallied} mcp --http --host ${cfg.mcp.host} --port ${toString cfg.mcp.port}";
        Restart = "on-failure";
        RestartSec = 60; # e.g. until the account in mcp.user exists
      };
    };
  };
}
