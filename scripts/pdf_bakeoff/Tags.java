// Print each tagged table row as a JSON list of cell strings, using PDFBox's structure tree and marked content.
// usage: java -cp pdfbox-app.jar Tags.java FILE.pdf

import java.io.File;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.PDPage;
import org.apache.pdfbox.pdmodel.documentinterchange.logicalstructure.PDMarkedContentReference;
import org.apache.pdfbox.pdmodel.documentinterchange.logicalstructure.PDStructureElement;
import org.apache.pdfbox.pdmodel.documentinterchange.logicalstructure.PDStructureNode;
import org.apache.pdfbox.pdmodel.documentinterchange.markedcontent.PDMarkedContent;
import org.apache.pdfbox.text.PDFMarkedContentExtractor;
import org.apache.pdfbox.text.TextPosition;

public class Tags {
    private static final Map<PDPage, Map<Integer, String>> TEXT = new HashMap<>();

    public static void main(String[] args) throws Exception {
        try (PDDocument doc = Loader.loadPDF(new File(args[0]))) {
            for (PDPage page : doc.getPages()) {
                PDFMarkedContentExtractor reader = new PDFMarkedContentExtractor();
                reader.processPage(page);
                Map<Integer, String> byId = new HashMap<>();
                reader.getMarkedContents().forEach(marked -> collect(marked, byId));
                TEXT.put(page, byId);
            }
            if (doc.getDocumentCatalog().getStructureTreeRoot() != null) {
                rows(doc.getDocumentCatalog().getStructureTreeRoot());
            }
        }
    }

    private static void collect(PDMarkedContent marked, Map<Integer, String> byId) {
        StringBuilder text = new StringBuilder();
        for (Object item : marked.getContents()) {
            if (item instanceof TextPosition position) {
                text.append(position.getUnicode());
            } else if (item instanceof PDMarkedContent inner) {
                collect(inner, byId);
            }
        }
        byId.merge(marked.getMCID(), text.toString(), String::concat);
    }

    private static void rows(PDStructureNode node) {
        for (Object kid : node.getKids()) {
            if (!(kid instanceof PDStructureElement element)) {
                continue;
            }
            if (!"TR".equals(element.getStructureType())) {
                rows(element);
                continue;
            }
            List<String> cells = new ArrayList<>();
            for (Object cell : element.getKids()) {
                if (cell instanceof PDStructureElement inner) {
                    cells.add('"' + text(inner, inner.getPage()).replaceAll("\\s+", " ").trim()
                            .replace("\\", "\\\\").replace("\"", "\\\"") + '"');
                }
            }
            System.out.println("[" + String.join(",", cells) + "]");
        }
    }

    private static String text(PDStructureElement element, PDPage inherited) {
        PDPage page = element.getPage() == null ? inherited : element.getPage();
        StringBuilder out = new StringBuilder();
        for (Object kid : element.getKids()) {
            if (kid instanceof PDStructureElement inner) {
                out.append(' ').append(text(inner, page));
            } else if (kid instanceof Integer id) {
                out.append(' ').append(TEXT.getOrDefault(page, Map.of()).getOrDefault(id, ""));
            } else if (kid instanceof PDMarkedContentReference reference) {
                PDPage own = reference.getPage() == null ? page : reference.getPage();
                out.append(' ').append(TEXT.getOrDefault(own, Map.of()).getOrDefault(reference.getMCID(), ""));
            }
        }
        return out.toString();
    }
}
