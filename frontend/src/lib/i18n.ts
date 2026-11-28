import { type VoiceLanguage } from "./voice";

export type TranslationKey =
  | "appName"
  | "hospitalSubtitle"
  | "demoDisclaimer"
  | "emergencyButton"
  | "emergencyTitle"
  | "emergencySubtitle"
  | "emergencyCall"
  | "emergencyDesk"
  | "emergencyLocation"
  | "emergencyInstructions"
  | "emergencyClose"
  | "langSelector"
  | "kioskInactivityWarning"
  | "kioskStayActive"
  | "homeHeroTitle"
  | "homeHeroSubtitle"
  | "tapToSpeak"
  | "tapToStop"
  | "listening"
  | "processing"
  | "speaking"
  | "typeQuestionPlaceholder"
  | "send"
  | "clear"
  | "retry"
  | "voiceConsentNotice"
  | "consentCheckbox"
  | "quickActionsTitle"
  | "qaFindDoctor"
  | "qaFindDoctorDesc"
  | "qaBookAppointment"
  | "qaBookAppointmentDesc"
  | "qaNavigation"
  | "qaNavigationDesc"
  | "qaFaqs"
  | "qaFaqsDesc"
  | "qaQueue"
  | "qaQueueDesc"
  | "backToHome"
  | "doctorsTitle"
  | "doctorsSubtitle"
  | "allDepartments"
  | "availableToday"
  | "bookWithDoctor"
  | "viewProfile"
  | "bookingTitle"
  | "bookingSubtitle"
  | "stepDoctor"
  | "stepDate"
  | "stepTime"
  | "stepPatient"
  | "stepReview"
  | "stepConfirmed"
  | "selectDoctorPrompt"
  | "selectDatePrompt"
  | "selectSlotPrompt"
  | "patientDetailsTitle"
  | "fullNameLabel"
  | "dobLabel"
  | "genderLabel"
  | "mobileLabel"
  | "reviewBookingTitle"
  | "confirmBookingBtn"
  | "confirmationSuccessTitle"
  | "bookingRefCode"
  | "roomLocationLabel"
  | "directionsToRoom"
  | "doneBtn"
  | "slotUnavailableTitle"
  | "slotUnavailableMsg"
  | "pickAlternativeSlot"
  | "navTitle"
  | "navSubtitle"
  | "originLabel"
  | "destinationLabel"
  | "accessibleRouteToggle"
  | "calculateRouteBtn"
  | "totalDistance"
  | "turnDirections"
  | "readAloudBtn"
  | "stopReadingBtn"
  | "faqsTitle"
  | "faqsSubtitle"
  | "popularQuestions"
  | "sourceLabel"
  | "effectiveDate"
  | "needHumanHelp"
  | "askReception"
  | "queueTitle"
  | "queueSubtitle"
  | "enterTokenPlaceholder"
  | "checkStatusBtn"
  | "currentServing"
  | "yourToken"
  | "estimatedWait"
  | "queueDisclaimer"
  | "staffPortalLink";

export const TRANSLATIONS: Record<VoiceLanguage, Record<TranslationKey, string>> = {
  "en-IN": {
    appName: "VoiceCare",
    hospitalSubtitle: "Multilingual Hospital Voice Assistant",
    demoDisclaimer: "Demonstration only — fictional hospital information.",
    emergencyButton: "Emergency Help",
    emergencyTitle: "Urgent Medical Assistance",
    emergencySubtitle: "For life-threatening emergencies, do not wait for the voice assistant.",
    emergencyCall: "Call Emergency: 112",
    emergencyDesk: "Hospital Emergency Desk: Ext. 999 / +91 (0) 79 5550 0108",
    emergencyLocation: "Emergency Bay: Ground Floor, East Wing, Direct Ambulance Ramp",
    emergencyInstructions:
      "Go immediately to the emergency reception or alert the nearest hospital staff member.",
    emergencyClose: "Return to Main Screen",
    langSelector: "Language",
    kioskInactivityWarning: "Are you still there? The kiosk will return home in",
    kioskStayActive: "I'm still here",
    homeHeroTitle: "How may we help you today?",
    homeHeroSubtitle: "Speak naturally in Gujarati, Hindi, or English — or use the touch options below.",
    tapToSpeak: "Tap to Speak",
    tapToStop: "Tap to Stop Listening",
    listening: "Listening… Speak clearly",
    processing: "Thinking & verifying hospital records…",
    speaking: "VoiceCare is speaking…",
    typeQuestionPlaceholder: "Or type your question or destination here…",
    send: "Send",
    clear: "Clear",
    retry: "Try Again",
    voiceConsentNotice:
      "Audio is processed securely for hospital assistance. VoiceCare does not retain personal voice recordings.",
    consentCheckbox: "I agree to audio transcription for this session.",
    quickActionsTitle: "Or choose a service to begin:",
    qaFindDoctor: "Find a Doctor",
    qaFindDoctorDesc: "Browse specialties, doctors, and schedule availability",
    qaBookAppointment: "Book Appointment",
    qaBookAppointmentDesc: "Reserve a doctor appointment in a few easy steps",
    qaNavigation: "Hospital Navigation",
    qaNavigationDesc: "Interactive map, wheelchair routes, and turn-by-turn directions",
    qaFaqs: "Hospital FAQs",
    qaFaqsDesc: "Visiting hours, lab services, admission & hospital facilities",
    qaQueue: "Check Queue Status",
    qaQueueDesc: "Track your token number and estimated waiting time",
    backToHome: "Back to Home",
    doctorsTitle: "Doctor Directory",
    doctorsSubtitle: "Find physicians and specialists across hospital departments.",
    allDepartments: "All Specialties",
    availableToday: "Available Today",
    bookWithDoctor: "Book Appointment",
    viewProfile: "View Details",
    bookingTitle: "Book an Outpatient Appointment",
    bookingSubtitle: "Select a doctor, pick an open slot, and confirm your visit.",
    stepDoctor: "1. Doctor",
    stepDate: "2. Date",
    stepTime: "3. Time Slot",
    stepPatient: "4. Patient Details",
    stepReview: "5. Confirm",
    stepConfirmed: "6. Confirmed",
    selectDoctorPrompt: "Choose a specialist:",
    selectDatePrompt: "Choose an appointment date:",
    selectSlotPrompt: "Select an available time slot:",
    patientDetailsTitle: "Patient Information (Fictional Demo)",
    fullNameLabel: "Full Name",
    dobLabel: "Date of Birth",
    genderLabel: "Gender",
    mobileLabel: "Mobile Number",
    reviewBookingTitle: "Please review your appointment details:",
    confirmBookingBtn: "Confirm & Reserve Slot",
    confirmationSuccessTitle: "Appointment Confirmed!",
    bookingRefCode: "Booking Reference",
    roomLocationLabel: "Clinic Location",
    directionsToRoom: "Get Directions on Floor Map",
    doneBtn: "Finished",
    slotUnavailableTitle: "Slot No Longer Available",
    slotUnavailableMsg: "Another patient has just reserved this slot. Please select another time.",
    pickAlternativeSlot: "View Alternative Slots",
    navTitle: "Hospital Wayfinding & Floor Map",
    navSubtitle: "Find your way to OPD clinics, diagnostic labs, and hospital facilities.",
    originLabel: "Starting From",
    destinationLabel: "Destination",
    accessibleRouteToggle: "Accessible route only (ramps & elevators, no stairs)",
    calculateRouteBtn: "Find Best Route",
    totalDistance: "Estimated walking distance",
    turnDirections: "Step-by-step directions",
    readAloudBtn: "Read Directions Aloud",
    stopReadingBtn: "Stop Reading",
    faqsTitle: "Hospital Information & FAQs",
    faqsSubtitle: "Verified answers grounded in official hospital policies.",
    popularQuestions: "Frequently Asked Questions",
    sourceLabel: "Verified Source",
    effectiveDate: "Effective Date",
    needHumanHelp: "Need additional help?",
    askReception: "Please visit the Main Reception Desk on the Ground Floor.",
    queueTitle: "Live Outpatient Queue Tracker",
    queueSubtitle: "Check your wait time and consultation room without personal details shown.",
    enterTokenPlaceholder: "Enter your Token Number (e.g., A-102 or VC-204)",
    checkStatusBtn: "Check Status",
    currentServing: "Now Consulting",
    yourToken: "Your Token",
    estimatedWait: "Estimated Wait Time",
    queueDisclaimer:
      "Wait times are operational estimates and do not determine clinical priority. If your condition worsens, please speak with nursing staff immediately.",
    staffPortalLink: "Staff Portal",
  },
  "hi-IN": {
    appName: "VoiceCare",
    hospitalSubtitle: "बहुभाषी अस्पताल आवाज सहायक",
    demoDisclaimer: "केवल प्रदर्शन हेतु — काल्पनिक अस्पताल जानकारी।",
    emergencyButton: "आपातकालीन सहायता",
    emergencyTitle: "तत्काल आपातकालीन सहायता",
    emergencySubtitle: "गंभीर जीवन-रक्षा स्थिति के लिए सहायक की प्रतीक्षा न करें।",
    emergencyCall: "आपातकालीन नंबर: 112",
    emergencyDesk: "अस्पताल आपातकालीन डेस्क: Ext. 999 / +91 (0) 79 5550 0108",
    emergencyLocation: "आपातकालीन कक्ष: ग्राउंड फ्लोर, ईस्ट विंग, एम्बुलेंस रैंप",
    emergencyInstructions: "तुरंत आपातकालीन रिसेप्शन पर जाएं या निकटतम अस्पताल कर्मचारी को सूचित करें।",
    emergencyClose: "मुख्य स्क्रीन पर वापस जाएं",
    langSelector: "भाषा",
    kioskInactivityWarning: "क्या आप अभी भी यहाँ हैं? कियोस्क वापस मुख्य पृष्ठ पर जाएगा:",
    kioskStayActive: "मैं यहीं हूँ",
    homeHeroTitle: "आज हम आपकी क्या मदद कर सकते हैं?",
    homeHeroSubtitle: "गुजराती, हिन्दी या अंग्रेजी में बोलें — या नीचे दिए गए विकल्पों को स्पर्श करें।",
    tapToSpeak: "बोलने के लिए स्पर्श करें",
    tapToStop: "सुनना बंद करें",
    listening: "सुन रहा है… कृपया स्पष्ट बोलें",
    processing: "अस्पताल जानकारी की पुष्टि की जा रही है…",
    speaking: "VoiceCare बोल रहा है…",
    typeQuestionPlaceholder: "या अपना प्रश्न या गंतव्य यहाँ लिखें…",
    send: "भेजें",
    clear: "हटाएं",
    retry: "पुनः प्रयास करें",
    voiceConsentNotice: "अस्पताल सहायता के लिए ऑडियो सुरक्षित रूप से प्रोसेस किया जाता है। VoiceCare आवाज सहेजता नहीं है।",
    consentCheckbox: "मैं इस सत्र के लिए ऑडियो प्रतिलेखन से सहमत हूँ।",
    quickActionsTitle: "या नीचे दिए गए विकल्पों में से चुनें:",
    qaFindDoctor: "डॉक्टर खोजें",
    qaFindDoctorDesc: "विशेषज्ञ, डॉक्टर और उनकी उपलब्धता देखें",
    qaBookAppointment: "अपॉइंटमेंट बुक करें",
    qaBookAppointmentDesc: "कुछ आसान चरणों में डॉक्टर से मिलने का समय आरक्षित करें",
    qaNavigation: "अस्पताल दिशा-निर्देश",
    qaNavigationDesc: "इंटरैक्टिव नक्शा, व्हीलचेयर मार्ग और चरणबद्ध दिशाएँ",
    qaFaqs: "अस्पताल जानकारी व FAQ",
    qaFaqsDesc: "मिलने का समय, लैब सेवाएँ, भर्ती और अस्पताल सुविधाएं",
    qaQueue: "कतार (Queue) स्थिति देखें",
    qaQueueDesc: "अपना टोकन नंबर और अनुमानित प्रतीक्षा समय जानें",
    backToHome: "मुख्य पृष्ठ",
    doctorsTitle: "डॉक्टर निर्देशिका",
    doctorsSubtitle: "अस्पताल के सभी विभागों के विशेषज्ञ डॉक्टर खोजें।",
    allDepartments: "सभी विभाग",
    availableToday: "आज उपलब्ध",
    bookWithDoctor: "अपॉइंटमेंट बुक करें",
    viewProfile: "विवरण देखें",
    bookingTitle: "ओपीडी अपॉइंटमेंट बुक करें",
    bookingSubtitle: "डॉक्टर चुनें, उपलब्ध समय चुनें और पुष्टि करें।",
    stepDoctor: "1. डॉक्टर",
    stepDate: "2. दिनांक",
    stepTime: "3. समय स्लॉट",
    stepPatient: "4. मरीज की जानकारी",
    stepReview: "5. समीक्षा",
    stepConfirmed: "6. पुष्टि",
    selectDoctorPrompt: "विशेषज्ञ डॉक्टर चुनें:",
    selectDatePrompt: "अपॉइंटमेंट की तारीख चुनें:",
    selectSlotPrompt: "उपलब्ध समय स्लॉट चुनें:",
    patientDetailsTitle: "मरीज की जानकारी (डेमो)",
    fullNameLabel: "पूरा नाम",
    dobLabel: "जन्म तिथि",
    genderLabel: "लिंग",
    mobileLabel: "मोबाइल नंबर",
    reviewBookingTitle: "कृपया अपने अपॉइंटमेंट विवरण की जांच करें:",
    confirmBookingBtn: "पुष्टि करें और स्लॉट आरक्षित करें",
    confirmationSuccessTitle: "अपॉइंटमेंट सफलतापूर्वक बुक हुआ!",
    bookingRefCode: "बुकिंग संदर्भ कोड",
    roomLocationLabel: "कमरा / स्थान",
    directionsToRoom: "नक्शे पर रास्ता देखें",
    doneBtn: "समाप्त",
    slotUnavailableTitle: "स्लॉट अब उपलब्ध नहीं है",
    slotUnavailableMsg: "किसी अन्य मरीज ने अभी यह स्लॉट बुक कर लिया है। कृपया दूसरा समय चुनें।",
    pickAlternativeSlot: "अन्य उपलब्ध स्लॉट देखें",
    navTitle: "अस्पताल दिशा-निर्देश व नक्शा",
    navSubtitle: "ओपीडी, जांच केंद्र और अस्पताल विभागों तक आसानी से पहुँचें।",
    originLabel: "शुरुआती स्थान",
    destinationLabel: "गंतव्य स्थान",
    accessibleRouteToggle: "केवल सुलभ मार्ग (रैंप और लिफ्ट, सीढ़ियां नहीं)",
    calculateRouteBtn: "सर्वोत्तम मार्ग खोजें",
    totalDistance: "अनुमानित दूरी",
    turnDirections: "कदम-दर-कदम दिशा-निर्देश",
    readAloudBtn: "दिशा-निर्देश बोलकर सुनाएं",
    stopReadingBtn: "आवाज बंद करें",
    faqsTitle: "अस्पताल जानकारी एवं अक्सर पूछे जाने वाले सवाल",
    faqsSubtitle: "आधिकारिक अस्पताल नीतियों से सत्यापित उत्तर।",
    popularQuestions: "अक्सर पूछे जाने वाले सवाल",
    sourceLabel: "सत्यापित स्रोत",
    effectiveDate: "प्रभावी तिथि",
    needHumanHelp: "कर्मचारी सहायता चाहिए?",
    askReception: "कृपया ग्राउंड फ्लोर पर मुख्य रिसेप्शन डेस्क पर संपर्क करें।",
    queueTitle: "लाइव ओपीडी कतार ट्रैकर",
    queueSubtitle: "बिना व्यक्तिगत विवरण दिखाए अपना टोकन और अनुमानित समय देखें।",
    enterTokenPlaceholder: "टोकन नंबर दर्ज करें (उदा. A-102 या VC-204)",
    checkStatusBtn: "स्थिति जांचें",
    currentServing: "वर्तमान में परामर्श",
    yourToken: "आपका टोकन",
    estimatedWait: "अनुमानित प्रतीक्षा समय",
    queueDisclaimer:
      "प्रतीक्षा समय केवल अनुमान है और यह चिकित्सकीय प्राथमिकता तय नहीं करता। यदि स्थिति गंभीर है, तो तुरंत नर्सिंग स्टाफ से संपर्क करें।",
    staffPortalLink: "स्टाफ पोर्टल",
  },
  "gu-IN": {
    appName: "VoiceCare",
    hospitalSubtitle: "બહુભાષી હોસ્પિટલ અવાજ સહાયક",
    demoDisclaimer: "માત્ર પ્રદર્શન માટે — કાલ્પનિક હોસ્પિટલ માહિતી.",
    emergencyButton: "ઇમરજન્સી સહાય",
    emergencyTitle: "તાત્કાલિક તબીબી સહાય",
    emergencySubtitle: "ગંભીર કટોકટી માટે સહાયકની રાહ ન જુઓ.",
    emergencyCall: "ઇમરજન્સી નંબર: 112",
    emergencyDesk: "હોસ્પિટલ ઇમરજન્સી ડેસ્ક: Ext. 999 / +91 (0) 79 5550 0108",
    emergencyLocation: "ઇમરજન્સી વિભાગ: ગ્રાઉન્ડ ફ્લોર, ઇસ્ટ વિંગ, એમ્બ્યુલન્સ રેમ્પ",
    emergencyInstructions: "તરત જ ઇમરજન્સી રિસેપ્શન પર જાઓ અથવા નજીકના હોસ્પિટલ સ્ટાફનો સંપર્ક કરો.",
    emergencyClose: "મુખ્ય સ્ક્રીન પર પાછા જાઓ",
    langSelector: "ભાષા",
    kioskInactivityWarning: "શું તમે હજી અહીં છો? કિઓસ્ક મુખ્ય પેજ પર પરત ફરશે:",
    kioskStayActive: "હું અહીં છું",
    homeHeroTitle: "આજે અમે તમને શું મદદ કરી શકીએ?",
    homeHeroSubtitle: "ગુજરાતી, હિન્દી અથવા અંગ્રેજીમાં બોલો — અથવા નીચેના વિકલ્પોને સ્પર્શ કરો.",
    tapToSpeak: "બોલવા માટે સ્પર્શ કરો",
    tapToStop: "સાંભળવાનું બંધ કરો",
    listening: "સાંભળી રહ્યું છે… સ્પષ્ટ બોલો",
    processing: "હોસ્પિટલ માહિતી ચકાસી રહ્યું છે…",
    speaking: "VoiceCare બોલી રહ્યું છે…",
    typeQuestionPlaceholder: "અથવા તમારો પ્રશ્ન કે વિભાગ અહીં લખો…",
    send: "મોકલો",
    clear: "સાફ કરો",
    retry: "ફરી પ્રયાસ કરો",
    voiceConsentNotice:
      "હોસ્પિટલ સહાય માટે ઑડિયો સુરક્ષિત રીતે પ્રોસેસ થાય છે. VoiceCare અવાજ સાચવતું નથી.",
    consentCheckbox: "હું આ સત્ર માટે ઑડિયો ટ્રાન્સક્રિપ્શન સાથે સંમત છું.",
    quickActionsTitle: "અથવા નીચેમાંથી કોઈ સેવા પસંદ કરો:",
    qaFindDoctor: "ડૉક્ટર શોધો",
    qaFindDoctorDesc: "વિભાગો, નિષ્ણાત ડૉક્ટરો અને ઉપલબ્ધતા તપાસો",
    qaBookAppointment: "એપોઇન્ટમેન્ટ બુક કરો",
    qaBookAppointmentDesc: "સરળ પગલાંઓમાં ડૉક્ટરની મુલાકાત આરક્ષિત કરો",
    qaNavigation: "હોસ્પિટલ નકશો અને રસ્તો",
    qaNavigationDesc: "ઇન્ટરેક્ટિવ નકશો, વ્હીલચેર માર્ગ અને દિશાનિર્દેશો",
    qaFaqs: "હોસ્પિટલ માહિતી અને પ્રશ્નો",
    qaFaqsDesc: "મુલાકાતનો સમય, લેબ સેવાઓ, દાખલ થવાની પ્રક્રિયા",
    qaQueue: "કતાર (Queue) સ્થિતિ જુઓ",
    qaQueueDesc: "તમારો ટોકન નંબર અને અંદાજિત પ્રતીક્ષા સમય તપાસો",
    backToHome: "મુખ્ય પેજ",
    doctorsTitle: "ડૉક્ટર ડિરેક્ટરી",
    doctorsSubtitle: "હોસ્પિટલના તમામ વિભાગોના નિષ્ણાત ડૉક્ટરો શોધો.",
    allDepartments: "બધા વિભાગો",
    availableToday: "આજે ઉપલબ્ધ",
    bookWithDoctor: "એપોઇન્ટમેન્ટ લો",
    viewProfile: "વિગત જુઓ",
    bookingTitle: "ઓપીડી એપોઇન્ટમેન્ટ બુક કરો",
    bookingSubtitle: "ડૉક્ટર પસંદ કરો, અનુકૂળ સમય પસંદ કરો અને ખાતરી કરો.",
    stepDoctor: "1. ડૉક્ટર",
    stepDate: "2. તારીખ",
    stepTime: "3. સમય સ્લોટ",
    stepPatient: "4. દર્દીની વિગત",
    stepReview: "5. ચકાસણી",
    stepConfirmed: "6. કન્ફર્મ",
    selectDoctorPrompt: "નિષ્ણાત ડૉક્ટર પસંદ કરો:",
    selectDatePrompt: "એપોઇન્ટમેન્ટની તારીખ પસંદ કરો:",
    selectSlotPrompt: "ઉપલબ્ધ સમય સ્લોટ પસંદ કરો:",
    patientDetailsTitle: "દર્દીની માહિતી (ડેમો)",
    fullNameLabel: "પૂરું નામ",
    dobLabel: "જન્મ તારીખ",
    genderLabel: "જાતિ (Gender)",
    mobileLabel: "મોબાઇલ નંબર",
    reviewBookingTitle: "કૃપા કરીને એપોઇન્ટમેન્ટ વિગતો તપાસો:",
    confirmBookingBtn: "ખાતરી કરો અને સ્લોટ બુક કરો",
    confirmationSuccessTitle: "એપોઇન્ટમેન્ટ સફળતાપૂર્વક બુક થઈ!",
    bookingRefCode: "બુકિંગ રેફરન્સ કોડ",
    roomLocationLabel: "ઓરડો / સ્થળ",
    directionsToRoom: "નકશા પર રસ્તો જુઓ",
    doneBtn: "પૂર્ણ",
    slotUnavailableTitle: "આ સમય હવે ઉપલબ્ધ નથી",
    slotUnavailableMsg: "અન્ય દર્દીએ હમણાં જ આ સ્લોટ આરક્ષિત કર્યો છે. કૃપા કરીને બીજો સમય પસંદ કરો.",
    pickAlternativeSlot: "બીજો સમય પસંદ કરો",
    navTitle: "હોસ્પિટલ નકશો અને માર્ગદર્શન",
    navSubtitle: "ઓપીડી, લેબોરેટરી અને અન્ય વિભાગો સુધી સરળતાથી પહોંચો.",
    originLabel: "શરૂઆતનું સ્થળ",
    destinationLabel: "જવાનું સ્થળ",
    accessibleRouteToggle: "માત્ર સુલભ માર્ગ (રેમ્પ અને લિફ્ટ, પગથિયાં નહીં)",
    calculateRouteBtn: "શ્રેષ્ઠ રસ્તો શોધો",
    totalDistance: "અંદાજિત અંતર",
    turnDirections: "પગલાંવાર દિશાનિર્દેશો",
    readAloudBtn: "રસ્તો બોલીને સંભળાવો",
    stopReadingBtn: "અવાજ બંધ કરો",
    faqsTitle: "હોસ્પિટલ માહિતી અને વારંવાર પૂછાતા પ્રશ્નો",
    faqsSubtitle: "હોસ્પિટલની અધિકૃત નીતિઓ અનુસાર ચકાસાયેલા જવાબો.",
    popularQuestions: "વારંવાર પૂછાતા પ્રશ્નો",
    sourceLabel: "ચકાસાયેલ સ્ત્રોત",
    effectiveDate: "અમલીકરણ તારીખ",
    needHumanHelp: "સ્ટાફની મદદ જોઈએ છે?",
    askReception: "ગ્રાઉન્ડ ફ્લોર પરના મુખ્ય રિસેપ્શન ડેસ્કનો સંપર્ક કરો.",
    queueTitle: "લાઈવ ઓપીડી કતાર ટ્રેકર",
    queueSubtitle: "કોઈપણ વ્યક્તિગત વિગતો દર્શાવ્યા વિના તમારો ટોકન અને સમય જુઓ.",
    enterTokenPlaceholder: "ટોકન નંબર દાખલ કરો (દા.ત. A-102 અથવા VC-204)",
    checkStatusBtn: "સ્થિતિ જુઓ",
    currentServing: "હાલમાં તપાસ ચાલુ છે",
    yourToken: "તમારો ટોકન",
    estimatedWait: "અંદાજિત પ્રતીક્ષા સમય",
    queueDisclaimer:
      "પ્રતીક્ષા સમય માત્ર અંદાજ છે અને તબીબી પ્રાથમિકતા નક્કી કરતો નથી. જો તબિયત ગંભીર હોય, તો તરત જ નર્સિંગ સ્ટાફનો સંપર્ક કરો.",
    staffPortalLink: "સ્ટાફ પોર્ટલ",
  },
};
