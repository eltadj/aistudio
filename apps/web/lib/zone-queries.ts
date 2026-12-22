"use client";
/** The files of a zone, and where its edit goes (L2-03). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import type { Asset } from "./lab";
import { key } from "./lab-queries";
import type { MediaItem } from "./media";
import { uploadFile } from "./upload";
import { type Point, boxOf, cropFile, frameCropFile, maskFile } from "./zone";

/**
 * The mask of the zone, and for a model that takes no mask the zone cut out of the picture,
 * stored as soon as the outline is finished: the estimate is then the one of the exact request.
 */
export function useZoneFiles(
  item: MediaItem,
  points: readonly Point[],
  { crop, atMs }: { crop: boolean; atMs: number },
) {
  const box = boxOf(points);
  return useQuery({
    queryKey: ["zone", item.assetId, points, crop, item.kind === "video" ? atMs : 0],
    enabled: Boolean(box && item.assetId && item.width && item.height),
    staleTime: Infinity,
    retry: false,
    queryFn: async (): Promise<{ mask: Asset; crop: Asset | null }> => {
      const mask = await uploadFile(await maskFile(points, item.width!, item.height!));
      if (!crop) return { mask, crop: null };
      const cut =
        item.kind === "video"
          ? await frameCropFile(item.src, atMs / 1000, box!)
          : await cropFile(item.src, box!);
      return { mask, crop: await uploadFile(cut) };
    },
  });
}

/** An edit asked outside an exploration (library, inbox) opens its own. */
export function useZoneExploration(universeId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (title: string) =>
      unwrap(
        await browserApi.POST("/api/v1/universes/{universe_id}/explorations", {
          params: { path: { universe_id: universeId! }, header: key() },
          body: { kind: "free", title },
        }),
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["explorations"] }),
  });
}
