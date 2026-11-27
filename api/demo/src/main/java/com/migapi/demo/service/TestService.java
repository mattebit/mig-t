package com.migapi.demo.service;

import com.migapi.demo.model.TestOutcome;
import com.migapi.demo.model.TestResultResponse;
import com.migapi.demo.model.HttpCaptureOIFBrowser;
import migt.HTTPReqRes;
import migt.MessageType;
import migt.Test;
import migt.Tools;
import org.json.JSONArray;
import org.json.JSONObject;
import org.springframework.core.io.ClassPathResource;
import org.springframework.core.io.Resource;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;
import org.springframework.core.io.support.ResourcePatternResolver;
import org.springframework.stereotype.Service;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.Collections;
import java.util.stream.Collectors;
import java.time.Instant;


@Service
public class TestService {

    private static final String TESTDATA_BASE = "/testdata/";

    private static final Logger log = LoggerFactory.getLogger(TestService.class);

    private static final String TESTS_DIR_PATH = "src/main/resources/testdata/tests"; 

    //metodo usato in select protocol
    public List<String> getTestFolderNames() {
        Path path = Paths.get(TESTS_DIR_PATH);

        // Verifica che il percorso esista e sia effettivamente una directory
        if (!Files.exists(path) || !Files.isDirectory(path)) {
            return Collections.emptyList();
        }

        try (var stream = Files.list(path)) {
            return stream
                    .filter(Files::isDirectory) // Prende solo le cartelle, esclude i file
                    .map(p -> p.getFileName().toString()) 
                    .toList();  
        } catch (IOException e) {
            e.printStackTrace();
            return Collections.emptyList();
        }
    }



    private String extractHost(String url) {
        if (url == null) return null;
        return java.net.URI.create(url).getHost();
    }

    private void saveCsvToFile(List<TestOutcome> outcomes) throws IOException {
        String csv = toCsv(outcomes);

        String timestamp = java.time.LocalDateTime.now()
                .format(java.time.format.DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss"));
        String filename = "test-results_" + timestamp + ".csv";

        Path outputDir = Paths.get("test-results");
        Files.createDirectories(outputDir);

        Path outputFile = outputDir.resolve(filename);
        Files.write(outputFile, csv.getBytes(StandardCharsets.UTF_8));

        log.info("CSV salvato in: {}", outputFile.toAbsolutePath());
    }

    private String toCsv(List<TestOutcome> outcomes) {
        StringBuilder sb = new StringBuilder();
        sb.append("testName,description,applicable,type,message\n");

        for (TestOutcome o : outcomes) {
            sb.append(csvEscape(o.getTestName())).append(",");
            sb.append(csvEscape(o.getDescription())).append(",");
            sb.append(o.isApplicable()).append(",");
            sb.append(csvEscape(o.getType())).append(",");
            sb.append(csvEscape(o.getMessage())).append("\n");
        }

        return sb.toString();
    }

    private String csvEscape(String value) {
        if (value == null) return "";
        if (value.contains(",") || value.contains("\"") || value.contains("\n")) {
            value = value.replace("\"", "\"\"");
            return "\"" + value + "\"";
        }
        return value;
    }

    public TestResultResponse test(String modalita, HttpCaptureOIFBrowser capture, String messaggioHTTPRes, String entita, String messaggio) {

        List<TestOutcome> outcomes = new ArrayList<>();
        int passedCount = 0;
        int totalCount = 0;

        try {
            String msgDefJson = readClasspathResource(TESTDATA_BASE + "msg_def.json");

            List<MessageType> messageTypes = Tools.readMsgTypesFromJson(msgDefJson);
            
        
            HTTPReqRes msg = new HTTPReqRes(
                capture.getUrl(),
                extractHost(capture.getUrl()),
                443,
                "https",
                null,
                capture.getBody(),
                capture.getRequestHeaders(),
                capture.getResponseHeaders(),
                capture.getStatus(),
                capture.getStatusText()   
            );
            
            log.info("HTTPReqRes costruito correttamente: host={}, status={}", msg.getHost(), msg.getStatus());

            List<HTTPReqRes> capturedMessages = new ArrayList<>();
    
            capturedMessages.add(msg);            

            String pathToTests = capture.getProtocol() + "/" + capture.getEntityFederationType() + "/" + capture.getType() ;
            List<Resource> testFiles = listTestFiles(modalita, pathToTests);
            
            for (Resource testFile : testFiles) {

                String testSuiteJson = readResource(testFile);

                JSONObject root = new JSONObject(testSuiteJson);

                JSONArray testsArr = root.getJSONArray("tests");
                
                for (int i = 0; i < testsArr.length(); i++) {
                    JSONObject testJson = testsArr.getJSONObject(i).getJSONObject("test");
                    if ("active".equalsIgnoreCase(testJson.optString("type"))) {
                        continue;   
                    }
                    try {
                        String url = capture.getUrl();
                        String target = "/.well-known"; 

                        int index = url.indexOf(target);
                        if (index != -1) {
                            url = url.substring(0, index);
                        }
                        String rawJsonString = testJson.toString();
                        if (rawJsonString.contains("{Receiver}")) {
                            rawJsonString = rawJsonString.replace("{Receiver}", url);
                            testJson = new JSONObject(rawJsonString); 
                        } else if (rawJsonString.contains("{entity_id}")) {
                            rawJsonString = rawJsonString.replace("{entity_id}", url);
                            testJson = new JSONObject(rawJsonString); 
                        } else if (rawJsonString.contains("{subordinate_entity_id}")) {
                            rawJsonString = rawJsonString.replace("{subordinate_entity_id}", url);
                            testJson = new JSONObject(rawJsonString); 
                        } else if (rawJsonString.contains("{now()}")) {
                            rawJsonString = rawJsonString.replace("{now()}", String.valueOf(Instant.now().getEpochSecond()));
                            testJson = new JSONObject(rawJsonString);
                        }
                        
                        String positionJWT = testJson.optString("position");
                       // log.info(testJson.toString());
                        Test test = new Test(testJson, messageTypes);
                        //log.info("Eseguo test: {} | message types: {}", testJson.optString("name"),testJson.optJSONArray("operations"));
                        boolean passed = test.execute(capturedMessages, messageTypes);

                        List<String[]> rows = test.getRows();
                        int totalMatched = rows.size();

                        String note = totalMatched == 0 ? " (nessun messaggio abbinato)" : "";
                        outcomes.add(new TestOutcome(
                                test.getName(),
                                test.getDescription(),
                                true,
                                "passive",
                                (passed ? "PASSED" : "FAILED") + note,
                                positionJWT
                        ));

                        totalCount++;
                        if (passed) passedCount+=1;
                    } catch (Throwable e) {
                        log.error("Errore nel test '{}'",  testJson.optString("name"), e);
                        outcomes.add(new TestOutcome( testJson.optString("name"), null, false, "passive",
                                "ERRORE: " + e.getMessage(), testJson.optString("position")));
                    }
                }
            }

        } catch (IOException e) {
            outcomes.add(new TestOutcome("errore", null, false, null,
                    "Errore di lettura dei file di test: " + e.getMessage(), null));
        } catch (Exception e) {
            outcomes.add(new TestOutcome("errore", null, false, null,
                    "Errore durante l'esecuzione dei test: " + e.getMessage(), null));
        }

        String summary = totalCount == 0
                ? "Nessun test eseguito"
                : passedCount + "/" + totalCount + " test passati";

         //salvataggio CSV -- da decidere se tenere o meno
       // try {
         //   saveCsvToFile(outcomes);
        //} catch (IOException e) {
          //  log.error("Errore nel salvataggio del CSV", e);
        //}


        return new TestResultResponse(summary, outcomes);
    }
 
    //legge i file di test
    private List<Resource> listTestFiles(String modalita, String pathToTests) throws IOException {
        ResourcePatternResolver resolver = new PathMatchingResourcePatternResolver();
        Resource[] all = resolver.getResources("classpath:" + TESTDATA_BASE + "tests/" +pathToTests+"/*.json");
        log.info("File di test trovati sul classpath: {}",
         Arrays.stream(all).map(Resource::getFilename).toList());
        Arrays.sort(all, (a, b) -> a.getFilename().compareTo(b.getFilename()));

        if (modalita == null || modalita.isBlank()) {
            return Arrays.asList(all);
        }

        List<Resource> filtered = new ArrayList<>();
        for (Resource r : all) {
            String name = r.getFilename() == null ? "" : r.getFilename().replace(".json", "");
            if (name.equalsIgnoreCase(modalita)) {
                filtered.add(r);
            }
        }
        return filtered.isEmpty() ? Arrays.asList(all) : filtered;
    }
    //legge i file in testdata
    private String readClasspathResource(String path) throws IOException {
        log.info("interno di readclasspath resource");
        return readResource(new ClassPathResource(path));
    }

    private String readResource(Resource resource) throws IOException {

        try (var in = resource.getInputStream()) {
            log.info("{}", resource.getInputStream());
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
    }
}