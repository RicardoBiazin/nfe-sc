"""Ponto de entrada: abre a interface (ou roda o autoteste do pacote)."""
import sys


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--autoteste":
        from nfe_sc.autoteste import main as autoteste
        return autoteste(sys.argv[2] if len(sys.argv) > 2 else None)
    from nfe_sc.interface.janela import executar
    return executar()


if __name__ == "__main__":
    sys.exit(main())
