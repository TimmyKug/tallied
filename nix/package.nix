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
  withMcp ? true,
}:
let
  version = (lib.importTOML ../backend/pyproject.toml).project.version;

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
      email-validator
      pydantic-settings
      argon2-cffi
      python-multipart
      httpx
      lxml
      openpyxl
      mt-940
      fints
      pynacl
    ]
    ++ uvicorn.optional-dependencies.standard
    ++ psycopg.optional-dependencies.pool or [ ]
    ++ lib.optional withMcp mcp;

  # nixpkgs pins slightly different versions than uv.lock; the test suite (run in CI against
  # PostgreSQL) is what guards compatibility.
  pythonRelaxDeps = true;
  pythonRemoveDeps = [ "psycopg-binary" ];
  doCheck = false;
  pythonImportsCheck = [
    "tallied.api.app"
    "tallied.importers.fints.sync"
  ];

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
