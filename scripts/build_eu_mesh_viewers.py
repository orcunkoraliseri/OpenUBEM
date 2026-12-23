from __future__ import annotations

import argparse

from openubem.viz import eu_mesh, eu_mesh_page


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and check the European 3D pages.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--site", choices=sorted(eu_mesh.CITIES))
    target.add_argument("--index", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if args.index:
        index = eu_mesh_page.build_index()
        for site, counts in index["cities"].items():
            print(site, counts["buildings"], counts["flats"], counts["blocks"])
        print(index["path"])
        return 0
    city = eu_mesh.CITIES[args.site]
    if not args.check_only:
        page = eu_mesh_page.build_page(city, lambda text: print(text, flush=True))
        print(
            f"{page['simulated']} simulated buildings drawn in full, {page['blocks']} as grey blocks, "
            f"{page['listed']} listed, {page['bytes'] / 1e6:.2f} MB, {page['seconds']} s"
        )
        print(page["path"])
        return 0

    result = eu_mesh.check_city(city, lambda text: print(text, flush=True))
    path = eu_mesh.write_check(result)

    print(f"trees: {result['trees']}")
    print(f"not confirmed: {', '.join(result['unconfirmed']) or 'none'}")
    print(f"largest distance between a model and its city outline: {result['max_metres_from_outline']} m")
    print(
        f"{result['passed']} of {result['expected']} pass "
        f"({result['present']} present, {result['built']} built), "
        f"meshing {result['build_seconds']} s, total {result['total_seconds']} s"
    )
    for name, row in result["quantities"].items():
        worst = row["worst_error"]
        if name in eu_mesh.COUNT_CHECKS:
            text = f"{worst}"
        else:
            text = f"{100 * worst:.3f}%"
        print(f"{name}: {row['within']}/{row['built']} within, worst {text} ({row['worst_id']})")
    print("failures:", ", ".join(result["failures"]) or "none")
    print(path)
    return 0 if not result["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
