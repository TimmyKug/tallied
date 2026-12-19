# Tallied as a Nix package: the Python backend with the built frontend bundled in
# $out/share/tallied/frontend (served at / unless TALLIED_FRONTEND_DIR says otherwise).
{
  lib,
  stdenvNoCC,
  python3Packages,
  nodejs,
  pnpm,
  fetchPnpmDeps,
  pnpmConfigHook,
  pytr,
  withMcp ? true,
  withTradeRepublic ? true,
}:
let
  version = (lib.importTOML ../backend/pyproject.toml).project.version;

  # Trade Republic sync needs pytr's v2 web login (0.4.10); nixpkgs may still have an older
  # one. Playwright is only for a browser-made login token Tallied doesn't use.
  pytrModule = python3Packages.toPythonModule (
    pytr.overridePythonAttrs (old: rec {
      version = "0.4.10";
      src = python3Packages.fetchPypi {
        pname = "pytr";
        inherit version;
        hash = "sha256-Qdu5RG0pD8NrIUELVUdQQIjn/fSabmN2dckA7DUzgdU=";
      };
      dependencies = builtins.filter (d: (d.pname or "") != "playwright") (old.dependencies or [ ]);
      pythonRemoveDeps = [ "playwright" ];
      doCheck = false;
    })
  );

  frontend = stdenvNoCC.mkDerivation (finalAttrs: {
    pname = "tallied-frontend";
    inherit version;
    src = lib.cleanSourceWith {
      src = ../frontend;
      filter =
        path: _:
        !builtins.elem (baseNameOf path) [
          "node_modules"
          "dist"
          "tsconfig.tsbuildinfo"
        ];
    };
    pnpmDeps = fetchPnpmDeps {
      inherit (finalAttrs) pname version src;
      pnpm = pnpm;
      fetcherVersion = 4;
      hash = "sha256-d1MzM9+N4L/OjE0Y5lP2lyTHwN+ihxJ939DLQ2h5CGg=";
    };
    nativeBuildInputs = [
      nodejs
      pnpm
      pnpmConfigHook
    ];
    buildPhase = ''
      runHook preBuild
      pnpm build
      runHook postBuild
    '';
    installPhase = ''
      runHook preInstall
      cp -r dist $out
      runHook postInstall
    '';
  });
in
python3Packages.buildPythonApplication {
  pname = "tallied";
  inherit version;
  pyproject = true;
  src = lib.cleanSourceWith {
    src = ../backend;
    filter = path: _: !(lib.hasInfix "/.venv" path || lib.hasInfix "__pycache__" path);
  };

  build-system = [ python3Packages.hatchling ];
  dependencies =
    with python3Packages;
    [
      fastapi
      uvicorn
      sqlalchemy
      psycopg
      alembic
      pydantic
      pydantic-settings
      argon2-cffi
      python-multipart
      httpx
      lxml
      openpyxl
      mt-940
      fints
      pynacl
      pyjwt
      cryptography
    ]
    ++ uvicorn.optional-dependencies.standard
    ++ psycopg.optional-dependencies.pool or [ ]
    ++ lib.optional withMcp mcp
    ++ lib.optional withTradeRepublic pytrModule;

  # nixpkgs pins slightly different versions than uv.lock; the test suite (run in CI against
  # PostgreSQL) is what guards compatibility.
  pythonRelaxDeps = true;
  pythonRemoveDeps = [ "psycopg-binary" ];
  doCheck = false;
  pythonImportsCheck = [
    "tallied.api.app"
    "tallied.importers.fints.sync"
    "tallied.importers.enablebanking.client"
    "jwt"
  ]
  ++ lib.optional withTradeRepublic "pytr.api";

  postInstall = ''
    mkdir -p $out/share/tallied
    ln -s ${frontend} $out/share/tallied/frontend
  '';
  makeWrapperArgs = [
    "--set-default"
    "TALLIED_FRONTEND_DIR"
    "${frontend}"
  ];

  passthru = { inherit frontend; };

  meta = {
    description = "Self-hosted personal finance: bank sync, categories, subscriptions, budgets";
    homepage = "https://github.com/TimmyKug/tallied";
    license = lib.licenses.mit;
    mainProgram = "tallied";
    platforms = lib.platforms.linux ++ lib.platforms.darwin;
  };
}
