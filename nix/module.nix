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
  // optionalAttrs (cfg.paperless.url != null) {
    TALLIED_PAPERLESS_URL = cfg.paperless.url;
  }
  // optionalAttrs (cfg.paperless.publicUrl != null) {
    TALLIED_PAPERLESS_PUBLIC_URL = cfg.paperless.publicUrl;
  }
  // optionalAttrs (cfg.paperless.tokenFile != null) {
    TALLIED_PAPERLESS_TOKEN_FILE = "%d/paperless_token";
  }
  // cfg.environment;

  # systemd credential IDs can't hold spaces etc. (a channel called "my phone" made the unit
  # fail with "Failed to deserialize: Invalid argument"), so channels get a hashed ID.
  credName = prefix: name: "${prefix}-${builtins.substring 0 16 (builtins.hashString "sha256" name)}";

  # Retry quickly at first (e.g. while PostgreSQL starts), then back off to hourly, so a
  # lasting failure doesn't fire an OnFailure alert every few seconds.
  backoff = {
    RestartSteps = 10;
    RestartMaxDelaySec = "1h";
  };

  credentials =
    lib.optional (cfg.secretKeyFile != null) "secret_key:${cfg.secretKeyFile}"
    ++ lib.optional (cfg.fintsProductIdFile != null) "fints_product_id:${cfg.fintsProductIdFile}"
    ++ lib.optional (cfg.database.passwordFile != null) "pgpass:${cfg.database.passwordFile}"
    ++ lib.optional (cfg.paperless.tokenFile != null) "paperless_token:${cfg.paperless.tokenFile}";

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

    paperless = {
      url = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "http://127.0.0.1:28981";
        description = ''
          Paperless-ngx API address as Tallied reaches it. With `tokenFile`, a transaction
          shows matching documents (invoices, receipts). Read-only, owner's session only.
        '';
      };
      publicUrl = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Paperless address for links in the browser (default: `url`).";
      };
      tokenFile = mkOption {
        type = types.nullOr types.path;
        default = null;
        description = "File with a Paperless API token (Profile → API auth token).";
      };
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

    users = mkOption {
      type = types.attrsOf (
        types.submodule {
          options = {
            admin = mkOption {
              type = types.bool;
              default = false;
              description = "Whether the user may manage tokens, bank connections and other users.";
            };
            name = mkOption {
              type = types.str;
              default = "";
              description = "Display name.";
            };
          };
        }
      );
      default = { };
      example = {
        "me@example.org".admin = true;
      };
      description = ''
        Accounts to create if missing, keyed by email. They get no password: use them with
        `trustedUserHeader` (or set a password later with `tallied-admin`). Existing accounts
        are left alone.
      '';
    };

    notifications = mkOption {
      type = types.attrsOf (
        types.submodule {
          options = {
            user = mkOption {
              type = types.str;
              description = "Email of the account the channel belongs to.";
            };
            kind = mkOption {
              type = types.enum [
                "ntfy"
                "webhook"
              ];
              default = "ntfy";
            };
            url = mkOption {
              type = types.str;
              example = "https://ntfy.example.org/money";
              description = "ntfy: server URL with the topic; webhook: the endpoint.";
            };
            tokenFile = mkOption {
              type = types.nullOr types.str;
              default = null;
              description = "File with an ntfy access token (read at service start).";
            };
            secretFile = mkOption {
              type = types.nullOr types.str;
              default = null;
              description = "File with a webhook signing secret.";
            };
            priority = mkOption {
              type = types.nullOr (types.ints.between 1 5);
              default = null;
            };
            events = mkOption {
              type = types.listOf types.str;
              default = [ ];
              example = [
                "transaction.salary"
                "bank.tan_required"
              ];
              description = "Event types to send; empty: all. See /api/meta for the list.";
            };
          };
        }
      );
      default = { };
      description = ''
        Notification channels, keyed by name, created or updated on every start. Channels
        added in the web app are not touched; a declared channel's settings are overwritten.
      '';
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
              "TALLIED_PAPERLESS_TOKEN_FILE"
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
      # Retried: on a first deploy the database may still be being created.
      startLimitIntervalSec = 0;
      serviceConfig = hardening // {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${tallied} migrate";
        Restart = "on-failure";
        RestartSec = 5;
        inherit (backoff) RestartSteps RestartMaxDelaySec;
      };
    };

    systemd.services.tallied-setup = mkIf (cfg.users != { } || cfg.notifications != { }) {
      description = "Tallied declared users and notification channels";
      after = [ "tallied-migrate.service" ];
      wants = [ "tallied-migrate.service" ];
      startLimitIntervalSec = 0;
      before = [
        "tallied.service"
        "tallied-worker.service"
        "tallied-mcp.service"
      ];
      wantedBy = [ "multi-user.target" ];
      inherit environment;
      serviceConfig = hardening // {
        Type = "oneshot";
        RemainAfterExit = true;
        # Retried until the schema is there (see tallied.service).
        Restart = "on-failure";
        RestartSec = 5;
        inherit (backoff) RestartSteps RestartMaxDelaySec;
        # Token and secret files are read as root (they usually are root-only secrets) and
        # handed over as credentials.
        LoadCredential =
          credentials
          ++ lib.flatten (
            lib.mapAttrsToList (
              name: ch:
              lib.optional (ch.tokenFile != null) "${credName "ntfy" name}:${ch.tokenFile}"
              ++ lib.optional (ch.secretFile != null) "${credName "webhook" name}:${ch.secretFile}"
            ) cfg.notifications
          );
        ExecStart = pkgs.writeShellScript "tallied-setup" (
          ''
            set -eu
          ''
          + lib.concatStrings (
            lib.mapAttrsToList (email: u: ''
              ${tallied} create-user ${lib.escapeShellArg email} --no-password --exist-ok \
                ${lib.optionalString u.admin "--admin"} --name ${lib.escapeShellArg u.name}
            '') cfg.users
          )
          + lib.concatStrings (
            lib.mapAttrsToList (name: ch: ''
              ${tallied} set-channel ${lib.escapeShellArg ch.user} --name ${lib.escapeShellArg name} \
                --kind ${ch.kind} --url ${lib.escapeShellArg ch.url} \
                ${lib.optionalString (ch.tokenFile != null) "--token-file \"$CREDENTIALS_DIRECTORY/${credName "ntfy" name}\""} \
                ${lib.optionalString (ch.secretFile != null) "--secret-file \"$CREDENTIALS_DIRECTORY/${credName "webhook" name}\""} \
                ${lib.optionalString (ch.priority != null) "--priority ${toString ch.priority}"} \
                --events ${lib.escapeShellArg (lib.concatStringsSep "," ch.events)}
            '') cfg.notifications
          )
        );
      };
    };

    systemd.services.tallied = {
      description = "Tallied web app";
      after = [
        "network.target"
        "tallied-migrate.service"
      ];
      # Wants, not Requires: if a migration attempt fails (e.g. the database isn't up yet on
      # the first deploy), the app must not be left stopped. It migrates itself before
      # starting (a no-op when up to date) and retries until the database is there.
      wants = [ "tallied-migrate.service" ];
      wantedBy = [ "multi-user.target" ];
      startLimitIntervalSec = 0;
      inherit environment;
      serviceConfig = hardening // {
        ExecStartPre = "${tallied} migrate";
        ExecStart = "${tallied} serve --host ${cfg.host} --port ${toString cfg.port}";
        Restart = "on-failure";
        RestartSec = 5;
        inherit (backoff) RestartSteps RestartMaxDelaySec;
      };
    };

    systemd.services.tallied-worker = {
      description = "Tallied background worker (bank sync, rules, notifications)";
      after = [
        "network-online.target"
        "tallied-migrate.service"
      ];
      wants = [
        "network-online.target"
        "tallied-migrate.service"
      ];
      startLimitIntervalSec = 0;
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
      after = [
        "tallied.service"
        "tallied-setup.service"
      ];
      wants = [ "tallied-migrate.service" ];
      startLimitIntervalSec = 0;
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
        inherit (backoff) RestartSteps RestartMaxDelaySec;
      };
    };
  };
}
