"""Gera componentes MSI para os arquivos do pacote PyInstaller."""

import argparse
from pathlib import Path
from uuid import UUID, uuid5
import xml.etree.ElementTree as ET


def write_manifest(bundle: Path, output: Path, upgrade_code: UUID, product: str) -> None:
    exe = bundle / "Robin.exe"
    if not exe.is_file() or not (bundle / "_internal" / "ui" / "index.html").is_file():
        raise ValueError("Use a pasta Robin recém-gerada pelo PyInstaller.")
    with exe.open("rb") as image:
        image.seek(0x3C)
        image.seek(int.from_bytes(image.read(4), "little"))
        if image.read(6) != b"PE\0\0\x64\x86":
            raise ValueError("Gere o Robin com o Python de 64 bits para x64.")

    wix = ET.Element("Wix", xmlns="http://wixtoolset.org/schemas/v4/wxs")
    fragment = ET.SubElement(wix, "Fragment")
    reference = ET.SubElement(fragment, "DirectoryRef", Id="ROBININSTALLDIR")
    components = ET.SubElement(fragment, "ComponentGroup", Id="RobinFiles")
    directories = {bundle: reference}
    owners: dict[Path, ET.Element] = {}
    key = rf"Software\mxndex7\{product}\Installer\Files"

    def get_directory(path: Path) -> ET.Element:
        if path not in directories:
            parent = get_directory(path.parent)
            suffix = uuid5(upgrade_code, path.relative_to(bundle).as_posix().casefold()).hex
            directories[path] = ET.SubElement(parent, "Directory", Id="D_" + suffix, Name=path.name)
        return directories[path]

    for path in sorted(bundle.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ValueError("O pacote contém um link do sistema de arquivos.")
        if not path.is_file():
            continue
        relative = path.relative_to(bundle)
        if relative != Path("Robin.exe") and relative.parts[0] != "_internal":
            raise ValueError(f"Arquivo extra na distribuição: {relative.name}")
        if any(part.casefold().startswith((".env", ".robin-backup")) or part.casefold().endswith(".robin-backup.zip")
               or part.casefold() in {
            "memory.md", "brain.json", "chatgpt-session.bin", "conversas", "retomadas.json", "sync.json",
            "sync-conversas.json", "capturas.json",
        } for part in relative.parts):
            raise ValueError("O pacote contém um arquivo reservado para dados locais.")
        identity = uuid5(upgrade_code, relative.as_posix().casefold())
        component = ET.SubElement(components, "Component", Id="C_" + identity.hex, Guid=str(identity),
                                  Directory=get_directory(path.parent).attrib["Id"])
        file_id = "RobinExe" if path == exe else "F_" + identity.hex
        ET.SubElement(component, "File", Id=file_id, Source=str(path))
        ET.SubElement(component, "RegistryValue", Root="HKCU", Key=key, Name=identity.hex,
                      Type="integer", Value="1", KeyPath="yes")
        owners.setdefault(path.parent, component)

    for path in reversed(directories):
        component = owners[path]
        directory_id = directories[path].attrib["Id"]
        ET.SubElement(component, "RemoveFolder", Id="R_" + directory_id, Directory=directory_id, On="uninstall")
        if path != bundle:
            owners.setdefault(path.parent, component)

    ET.indent(wix)
    ET.ElementTree(wix).write(output, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("upgrade_code", type=UUID)
    parser.add_argument("product")
    arguments = parser.parse_args()
    write_manifest(arguments.bundle.resolve(), arguments.output, arguments.upgrade_code, arguments.product)
