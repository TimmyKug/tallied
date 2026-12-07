{
  description = "Tallied: self-hosted personal finance";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: rec {
        tallied = pkgs.callPackage ./nix/package.nix { };
        default = tallied;
      });

      nixosModules.default = import ./nix/module.nix self;
      nixosModules.tallied = self.nixosModules.default;

      overlays.default = final: _: { tallied = final.callPackage ./nix/package.nix { }; };

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = with pkgs; [
            uv
            python3
            nodejs
            pnpm
            postgresql
          ];
        };
      });

      checks = forAll (
        pkgs:
        {
          package = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
        }
        // nixpkgs.lib.optionalAttrs pkgs.stdenv.isLinux {
          module = pkgs.testers.runNixOSTest (import ./nix/test.nix self);
        }
      );

      formatter = forAll (pkgs: pkgs.nixfmt);
    };
}
